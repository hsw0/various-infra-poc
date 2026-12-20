window.addEventListener('message', event => {
  if (event.origin !== location.origin || event.source !== parent || typeof event.data?.definition !== 'string') return;
  window.Scalar.createApiReference('#reference', {
    content: event.data.definition,
    httpClients: ['http/http1.1', 'shell/curl', 'js/fetch'],
    featuredClients: ['http/http1.1', 'shell/curl', 'js/fetch'],
    defaultHttpClient: { targetKey: 'http', clientKey: 'http1.1' },
    customFetch: (input, init) => window.sendTestRequest(new Request(input, init)),
    hideTestRequestButton: event.data.referenceOnly,
    showDeveloperTools: 'never',
    withDefaultFonts: false,
    telemetry: false,
    agent: { disabled: true },
    persistAuth: false,
  });
});
