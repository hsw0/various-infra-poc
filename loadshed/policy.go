package main

import (
	"cmp"
	"encoding/json"
	"log"
	"slices"
	"strings"
	"time"
)

type key struct{ Route, Tenant string }
type traffic struct{ Requests, Bytes int64 }
type bucket map[key]traffic

func (b bucket) add(k key, t traffic) {
	old := b[k]
	b[k] = traffic{old.Requests + t.Requests, old.Bytes + t.Bytes}
}

const reportTTL = 5 * time.Second

type policy struct {
	start                     time.Time
	window                    int64
	buckets                   map[int64]bucket
	blocked                   map[key]bool
	cpu                       float64
	report, sampleAt, widenAt time.Time
	next                      int
}

func newPolicy(start time.Time, window int64) *policy {
	return &policy{start: start, window: window, buckets: make(map[int64]bucket), blocked: make(map[key]bool), next: 1}
}

func (p *policy) trim(now time.Time) int64 {
	sec := int64(now.Sub(p.start) / time.Second)
	for t := range p.buckets {
		if t <= sec-2*p.window {
			delete(p.buckets, t)
		}
	}
	return sec
}

func (p *policy) record(now time.Time, k key, t traffic) {
	sec := p.trim(now)
	if p.buckets[sec] == nil {
		p.buckets[sec] = make(bucket)
	}
	p.buckets[sec].add(k, t)
}

func (p *policy) totals(now time.Time) (bucket, bucket) {
	sec := p.trim(now)
	current, previous := make(bucket), make(bucket)
	for t, b := range p.buckets {
		dst := current
		if t <= sec-p.window {
			dst = previous
		}
		for k, v := range b {
			dst.add(k, v)
		}
	}
	return current, previous
}

// Compare shares within each metric so that byte counts cannot dominate request counts.
func rank(b bucket) []key {
	var requests, bytes int64
	keys := make([]key, 0, len(b))
	for k, t := range b {
		keys = append(keys, k)
		requests += t.Requests
		bytes += t.Bytes
	}
	score := func(k key) (float64, float64) {
		t := b[k]
		r := float64(t.Requests) / float64(max(1, requests))
		s := float64(t.Bytes) / float64(max(1, bytes))
		return max(r, s), r + s
	}
	slices.SortFunc(keys, func(a, b key) int {
		x, y := score(a)
		u, v := score(b)
		return cmp.Or(cmp.Compare(u, x), cmp.Compare(v, y), cmp.Compare(a.Route, b.Route), cmp.Compare(a.Tenant, b.Tenant))
	})
	return keys
}

func (p *policy) candidates(now time.Time) []key {
	current, previous := p.totals(now)
	growing := make(bucket)
	for k, t := range current {
		if p.blocked[k] {
			delete(current, k)
			continue
		}
		if now.Sub(p.start) < time.Duration(2*p.window)*time.Second {
			continue
		}
		old := previous[k]
		delta := traffic{max(0, t.Requests-old.Requests), max(0, t.Bytes-old.Bytes)}
		if delta != (traffic{}) {
			growing[k] = delta
			delete(current, k)
		}
	}
	return append(rank(growing), rank(current)...)
}

func (p *policy) release() {
	clear(p.blocked)
	p.next = 1
	p.widenAt = time.Time{}
}

func (p *policy) expire(now time.Time) {
	if !p.report.IsZero() && now.Sub(p.report) >= reportTTL {
		p.resetCPU()
	}
}

func (p *policy) resetCPU() {
	p.report = time.Time{}
	p.sampleAt = time.Time{}
	p.cpu = 0
	p.release()
}

func (p *policy) sample(now time.Time, cpu float64) {
	p.sampleAtTime(now, cpu, now)
}

func (p *policy) sampleAtTime(now time.Time, cpu float64, stamp time.Time) {
	p.expire(now)
	p.report = stamp
	if !p.sampleAt.IsZero() {
		if now.Sub(p.sampleAt) < time.Second {
			return
		}
		cpu = 0.65*p.cpu + 0.35*cpu
	}
	p.sampleAt = now
	p.cpu = cpu
	if cpu < 0.65 {
		if len(p.blocked) > 0 {
			log.Printf("release at cpu=%.3f", cpu)
		}
		p.release()
	} else if cpu > 0.85 && !now.Before(p.widenAt) {
		keys := p.candidates(now)
		if len(keys) == 0 {
			return
		}
		additions := keys[:min(p.next, len(keys))]
		if len(p.blocked) > 0 {
			p.next *= 2
		}
		for _, k := range additions {
			p.blocked[k] = true
		}
		p.widenAt = now.Add(7 * time.Second)
		log.Printf("shed %v at cpu=%.3f", additions, cpu)
	}
}

func reportedCPU(value string) (float64, bool) {
	text, ok := strings.CutPrefix(value, "JSON ")
	var report struct {
		CPU *float64 `json:"cpu_utilization"`
	}
	if !ok || json.Unmarshal([]byte(text), &report) != nil || report.CPU == nil {
		return 0, false
	}
	v := *report.CPU
	return v, v >= 0 && v <= 1
}
