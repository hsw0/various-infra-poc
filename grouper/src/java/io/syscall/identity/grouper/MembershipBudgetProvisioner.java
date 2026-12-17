package io.syscall.identity.grouper;

import edu.internet2.middleware.grouper.app.loader.GrouperLoader;
import edu.internet2.middleware.grouper.app.provisioning.GrouperProvisioningLists;
import edu.internet2.middleware.grouper.app.provisioning.GrouperProvisioningLogic;
import edu.internet2.middleware.grouper.app.provisioning.GrouperProvisioningTranslator;
import edu.internet2.middleware.grouper.app.provisioning.GrouperProvisioningType;
import edu.internet2.middleware.grouper.app.provisioning.ProvisioningMembership;
import edu.internet2.middleware.grouper.app.provisioning.targetDao.GrouperProvisionerDaoCapabilities;
import edu.internet2.middleware.grouper.app.provisioning.targetDao.TargetDaoSendChangesToTargetRequest;
import edu.internet2.middleware.grouper.app.provisioning.targetDao.TargetDaoSendChangesToTargetResponse;
import edu.internet2.middleware.grouper.app.sqlProvisioning.SqlProvisioner;
import edu.internet2.middleware.grouper.app.sqlProvisioning.SqlProvisionerConfiguration;
import edu.internet2.middleware.grouper.app.sqlProvisioning.SqlProvisioningDao;
import edu.internet2.middleware.grouper.util.GrouperUtil;
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;

/** One internal budget per direct membership. Each directory syncs access independently. */
public final class MembershipBudgetProvisioner extends SqlProvisioner {
  private record Seat(String seat, String cents) {}
  private record Plan(String service, long id, Map<String, Seat> seatsBySubjectId) {}
  private final Map<String, Plan> plans = new HashMap<>();
  private final Map<String, IllegalStateException> blocked = new HashMap<>();

  public static class Config extends SqlProvisionerConfiguration {
    @Override
    public String getPropertyValueThatIdentifiesThisConfig() {
      return MembershipBudgetProvisioner.class.getName();
    }

    // Reuse the SQL connector's metadata from grouper-loader.base.properties.
    @Override
    public String getPropertySuffixThatIdentifiesThisConfig() {
      return null;
    }

    @Override
    public String getConfigIdThatIdentifiesThisConfig() {
      return "someSqlProvisioner";
    }
  }

  @Override
  protected Class<Sync> grouperProvisioningLogicClass() {
    return Sync.class;
  }

  public static class Sync extends GrouperProvisioningLogic {
    @Override
    public void provision() {
      var budgets = (MembershipBudgetProvisioner) getGrouperProvisioner();
      if (budgets.retrieveGrouperProvisioningBehavior().getGrouperProvisioningType()
          != GrouperProvisioningType.fullProvisionFull) {
        throw new IllegalStateException("Membership budgets require a full sync");
      }
      // Full sync uses Grouper's SQL membership cache. Let the worker catch up to
      // committed changes before publishing the snapshot from the source tables.
      GrouperLoader.waitForChangeLogTempToEntityProcess(180);
      budgets.plans.clear();
      budgets.blocked.clear();
      for (Object[] target : new GcDbAccess().sql(
          "select target_id, group_id from license.budget_targets order by target_id").selectList(Object[].class)) {
        String service = (String) target[0];
        String group = (String) target[1];
        long id;
        try {
          id = GrouperDataSource.ledger().publish(service);
        } catch (IllegalStateException ex) {
          // Waiting for the last return in one service must not stop another service's sync.
          budgets.blocked.put(group, ex);
          continue;
        }
        budgets.getDebugMap().put("budgetPlan." + service, id);
        var seats = new HashMap<String, Seat>();
        for (Object[] row : new GcDbAccess().sql(
            "select subject_id, seat, cents from license.budget_input where plan_id = ? and group_id = ?")
            .bindVars(id, group).selectList(Object[].class)) {
          seats.put((String) row[0], new Seat((String) row[1], (String) row[2]));
        }
        budgets.plans.put(group, new Plan(service, id, seats));
      }
      super.provision();
      if (!budgets.blocked.isEmpty()) throw budgets.blocked.values().iterator().next();
    }
  }

  private Plan lookup(ProvisioningMembership membership) {
    String group = membership.retrieveAttributeValueString("group_id");
    if (group == null || group.isBlank()) throw new IllegalStateException("Missing budget group");
    if (blocked.containsKey(group)) return null;
    var plan = plans.get(group);
    if (plan == null || !plan.seatsBySubjectId().containsKey(membership.retrieveAttributeValueString("subject_id"))) {
      // A membership may have reached Grouper's cache after this group was captured.
      blocked.put(group, new IllegalStateException("Membership outside budget snapshot for group " + group));
      return null;
    }
    return plan;
  }

  @Override
  protected Class<Translator> grouperTranslatorClass() {
    return Translator.class;
  }

  public static class Translator extends GrouperProvisioningTranslator {
    @Override
    public List<ProvisioningMembership> translateGrouperToTargetMemberships(
        List<ProvisioningMembership> memberships, boolean includeDelete) {
      var translated = super.translateGrouperToTargetMemberships(memberships, includeDelete);
      var budgets = (MembershipBudgetProvisioner) getGrouperProvisioner();
      for (var membership : translated) {
        // Grouper also translates old deletions after both the membership and the
        // ledger row are gone. Only require a snapshot for an actual target write.
        var plan = budgets.plans.get(membership.retrieveAttributeValueString("group_id"));
        var seat = plan == null ? null : plan.seatsBySubjectId().get(membership.retrieveAttributeValueString("subject_id"));
        if (seat == null) seat = new Seat("REVIEW", null);
        membership.assignAttributeValue("seat", seat.seat());
        membership.assignAttributeValue("cents", seat.cents());
      }
      return translated;
    }
  }

  @Override
  protected Class<Target> grouperTargetDaoClass() {
    return Target.class;
  }

  public static class Target extends SqlProvisioningDao {
    @Override
    public void registerGrouperProvisionerDaoCapabilities(GrouperProvisionerDaoCapabilities capabilities) {
      super.registerGrouperProvisionerDaoCapabilities(capabilities);
      capabilities.setCanSendChangesToTarget(true);
    }

    @Override
    public TargetDaoSendChangesToTargetResponse sendChangesToTarget(TargetDaoSendChangesToTargetRequest request) {
      if (request.getTargetObjectReplaces() != null
          && !request.getTargetObjectReplaces().getProvisioningMemberships().isEmpty()) {
        throw new IllegalStateException("Whole-group replacement is not supported");
      }
      var budgets = (MembershipBudgetProvisioner) getGrouperProvisioner();
      Map<String, Map<String, ProvisioningMembership>> rows = new HashMap<>();
      Map<String, Map<String, String>> actions = new HashMap<>();
      Map<String, GrouperProvisioningLists> changes = Map.of("ADD", request.getTargetObjectInserts(),
          "UPDATE", request.getTargetObjectUpdates(), "REMOVE", request.getTargetObjectDeletes());
      changes.forEach((action, objects) -> {
        if (!GrouperUtil.nonNull(objects.getProvisioningGroups()).isEmpty()
            || !GrouperUtil.nonNull(objects.getProvisioningEntities()).isEmpty()) {
          throw new IllegalStateException("Only membership budgets can change");
        }
        for (var membership : GrouperUtil.nonNull(objects.getProvisioningMemberships())) {
          String group = membership.retrieveAttributeValueString("group_id");
          if (budgets.lookup(membership) == null) {
            finish(membership, budgets.blocked.get(group));
            continue;
          }
          String subject = membership.retrieveAttributeValueString("subject_id");
          if (rows.computeIfAbsent(group, k -> new HashMap<>()).putIfAbsent(subject, membership) != null) {
            var failure = new IllegalStateException("Duplicate membership budget change for group " + group);
            budgets.blocked.put(group, failure);
            finish(membership, failure);
            continue;
          }
          actions.computeIfAbsent(group, k -> new HashMap<>()).put(subject, action);
        }
      });
      actions.forEach((group, requested) -> {
        // A later row may have blocked a group whose earlier changes are already queued.
        var failure = budgets.blocked.get(group);
        if (failure != null) {
          rows.get(group).values().forEach(row -> finish(row, failure));
          return;
        }
        var plan = budgets.plans.get(group);
        try {
          GrouperDataSource.ledger().applyBudget(plan.service(), plan.id(), GrouperUtil.jsonConvertToNoWrap(requested));
        } catch (IllegalStateException ex) {
          budgets.blocked.put(group, ex);
          rows.get(group).values().forEach(row -> finish(row, ex));
          return;
        }
        var verified = new HashSet<>(new GcDbAccess().sql(
            "select subject_id from license.worklist where plan_id = ? and status = 'VERIFIED'")
            .bindVars(plan.id()).selectList(String.class));
        rows.get(group).forEach((subject, row) -> finish(row, verified.contains(subject)
            ? null : new IllegalStateException("Check budget plan " + plan.id())));
      });
      return new TargetDaoSendChangesToTargetResponse();
    }

    private static void finish(ProvisioningMembership row, IllegalStateException failure) {
      row.setProvisioned(failure == null);
      if (failure != null) row.setException(failure);
      for (var change : GrouperUtil.nonNull(row.getInternal_objectChanges())) change.setProvisioned(failure == null);
    }
  }
}
