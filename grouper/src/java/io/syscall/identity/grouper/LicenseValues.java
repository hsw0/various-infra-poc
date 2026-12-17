package io.syscall.identity.grouper;

import edu.internet2.middleware.grouper.Membership;
import edu.internet2.middleware.grouper.attr.value.AttributeAssignValue;
import edu.internet2.middleware.grouper.hooks.AttributeAssignValueHooks;
import edu.internet2.middleware.grouper.hooks.beans.HooksAttributeAssignValueBean;
import edu.internet2.middleware.grouper.hooks.beans.HooksContext;
import edu.internet2.middleware.grouper.hooks.logic.HookVeto;
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess;

/** Apply the same checks to the membership UI, GSH and WS writes. */
public final class LicenseValues extends AttributeAssignValueHooks {
  private static final String SEAT = "app:license:seatType";
  private static final String LIMIT = "app:license:monthlyLimitCents";

  @Override
  public void attributeAssignValuePreInsert(HooksContext context, HooksAttributeAssignValueBean bean) {
    validate(bean.getAttributeAssignValue());
  }

  @Override
  public void attributeAssignValuePreUpdate(HooksContext context, HooksAttributeAssignValueBean bean) {
    validate(bean.getAttributeAssignValue());
  }

  private static void validate(AttributeAssignValue value) {
    var assignment = value.getAttributeAssign();
    String attribute = assignment.getAttributeDefName().getName();
    if (!SEAT.equals(attribute) && !LIMIT.equals(attribute)) return;

    Membership owner = assignment.getOwnerMembership();
    if (owner == null || !owner.isImmediate() || !"members".equals(owner.getListName())
        || !"ad".equals(owner.getMember().getSubjectSourceId()) || owner.getOwnerGroupId() == null) {
      throw new HookVeto("license.owner", "AD 사용자의 직접 멤버십에만 설정할 수 있습니다.");
    }
    String group = owner.getOwnerGroup().getName();
    var choices = new GcDbAccess().sql("""
        select o.seat, o.max_cents from license.seat_options o
        join ext.portal_seat_products p on p.service = o.target_id
        where p.group_name = ?
        """).bindVars(group).selectList(Object[].class);
    if (choices.isEmpty()) {
      throw new HookVeto("license.owner", "좌석 정책이 등록된 사용자 그룹을 선택하세요.");
    }
    String seat = SEAT.equals(attribute) ? value.getValueString()
        : owner.getAttributeValueDelegate().retrieveValueString(SEAT);
    // GcDbAccess may return a BigDecimal even for the integer max_cents column.
    var maximum = choices.stream().filter(row -> row[0].equals(seat))
        .mapToLong(row -> ((Number) row[1]).longValue()).findFirst();
    if (SEAT.equals(attribute)) {
      if (maximum.isEmpty()) {
        throw new HookVeto("license.seat", "등록된 좌석을 선택하세요. "
            + String.join(", ", choices.stream().map(row -> (String) row[0]).toList()));
      }
      Long limit = owner.getAttributeValueDelegate().retrieveValueInteger(LIMIT);
      if (limit != null && limit > maximum.getAsLong()) {
        throw new HookVeto("license.view", "View로 바꾸려면 월 한도를 먼저 0으로 설정하세요.");
      }
    } else {
      Long cents = value.getValueInteger();
      if (cents == null || cents < 0 || cents > Integer.MAX_VALUE) {
        throw new HookVeto("license.limit", "월 한도는 0~2147483647 사이의 정수로 입력하세요 (USD 센트).");
      }
      if (maximum.isPresent() && cents > maximum.getAsLong()) {
        throw new HookVeto("license.view", "View의 월 한도는 0입니다. 유료 좌석으로 먼저 변경하세요.");
      }
    }
  }
}
