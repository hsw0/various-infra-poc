import type { DatabaseService, LoggerService, SchedulerService } from '@backstage/backend-plugin-api';
import type { NotificationService } from '@backstage/plugin-notifications-node';

const titles = { request: '승인 요청', approve: '신청 승인', disapprove: '신청 반려' };
type Event = {
  id: string;
  recipient: string;
  action: keyof typeof titles;
};

export async function scheduleNotifications(
  database: DatabaseService,
  scheduler: SchedulerService,
  notifications: NotificationService,
  logger: LoggerService,
) {
  const db = await database.getClient();
  await db.raw(`CREATE TABLE IF NOT EXISTS groups.notification_receipts (
    id varchar(126) NOT NULL, action varchar(32) NOT NULL, recipient varchar(126) NOT NULL,
    PRIMARY KEY (id, action, recipient)
  )`);
  const batchSize = 50;
  let cursor: Event | undefined;
  await scheduler.scheduleTask({
    id: 'workflow-notifications', frequency: { seconds: 15 }, timeout: { minutes: 2 },
    fn: async (signal: AbortSignal) => {
      // On an empty registry the workflow view appears after Grouper creates its tables.
      const ready = await db.raw("SELECT to_regclass('ext.portal_workflow_notifications') AS view");
      if (!ready.rows[0].view) return;
      const afterCursor = cursor ? 'AND (e.id, e.action, e.recipient) > (?, ?, ?)' : '';
      const bindings = cursor ? [cursor.id, cursor.action, cursor.recipient] : [];
      const pending = await db.raw(`SELECT e.id, e.action, e.recipient FROM ext.portal_workflow_notifications e
        LEFT JOIN groups.notification_receipts r USING (id, action, recipient)
        WHERE r.id IS NULL ${afterCursor}
        ORDER BY e.id, e.action, e.recipient LIMIT ?`, [...bindings, batchSize + 1]);
      const events = pending.rows as Event[];
      for (const event of events.slice(0, batchSize)) {
        if (signal.aborted) return;
        // Advance past failed sends too. They remain pending for the next pass.
        cursor = event;
        const { id, recipient, action } = event;
        try {
          // A decision, handover or account rename can happen after polling. Keep
          // the GUID in the receipt and resolve the current login only for delivery.
          const current = await db.raw(`SELECT recipient_login, workflow_name FROM ext.portal_workflow_notifications
            WHERE id = ? AND action = ? AND recipient = ?`, [id, action, recipient]);
          if (current.rows.length !== 1 || signal.aborted) continue;
          const { recipient_login: login, workflow_name: title } = current.rows[0] as {
            recipient_login: string; workflow_name: string | null;
          };
          if (!login) continue;
          const name = title?.trim() || '업무 도구';
          await notifications.send({
            recipients: { type: 'entity', entityRef: 'user:default/' + login },
            payload: {
              title: titles[action] + ' · ' + name,
              link: action === 'request' ? '/approvals' : '/my-requests',
              topic: '업무 도구',
              scope: `workflow:${id}:${action}`,
              severity: 'normal',
            },
          });
          await db('groups.notification_receipts').insert({ id, action, recipient }).onConflict().ignore();
        } catch (error) {
          logger.warn('Grouper workflow notification failed', {
            id, action, recipient, error: error instanceof Error ? error.message : String(error),
          });
        }
      }
      if (events.length <= batchSize) cursor = undefined;
    },
  });
}
