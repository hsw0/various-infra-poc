import { Content } from '@backstage/core-components';
import { createFrontendModule } from '@backstage/frontend-plugin-api';
import { EntityRefLinks, getEntityRelations, useEntity } from '@backstage/plugin-catalog-react';
import org from '@backstage/plugin-org/alpha';
import settings from '@backstage/plugin-user-settings/alpha';
import { UserSettingsAppearanceCard, UserSettingsIdentityCard, UserSettingsMenu } from '@backstage/plugin-user-settings';
import Grid from '@material-ui/core/Grid';
import { loadProfiles } from '@portal/plugin-grouper';

async function loadGeneralSettings() {
  const { MyProfile } = await loadProfiles();
  return (
    <Content>
      <Grid container spacing={3}>
        <Grid item xs={12}><MyProfile menu={<UserSettingsMenu />} /></Grid>
        <Grid item xs={12} md={6}><UserSettingsAppearanceCard /></Grid>
        <Grid item xs={12} md={6}><UserSettingsIdentityCard /></Grid>
      </Grid>
    </Content>
  );
}

async function loadUserCard() {
  const [{ ColleagueProfile }, { UserProfileCard }] = await Promise.all([loadProfiles(), import('@backstage/plugin-org')]);
  function UserCard() {
    const { entity } = useEntity();
    const { name, namespace } = entity.metadata;
    const groups = getEntityRelations(entity, 'memberOf', { kind: 'Group' });
    if (namespace !== 'default' || !groups.some(group => group.namespace === 'default' && group.name === 'employees')) {
      return <UserProfileCard />;
    }
    return <ColleagueProfile key={name} login={name} groups={<EntityRefLinks entityRefs={groups} />}
      fallback={<UserProfileCard />} />;
  }
  return <UserCard />;
}

export const profileSettings = createFrontendModule({
  pluginId: 'user-settings',
  extensions: [settings.getExtension('sub-page:user-settings/general').override({
    params: { loader: loadGeneralSettings },
  })],
});

export const profileCatalog = createFrontendModule({
  pluginId: 'org',
  extensions: [org.getExtension('entity-card:org/user-profile').override({
    params: { loader: loadUserCard },
  })],
});
