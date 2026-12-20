import { createApp } from '@backstage/frontend-defaults';
import { navModule } from './modules/nav';
import { portalMessages } from './modules/portalMessages';
import { profileCatalog, profileSettings } from './modules/profiles';
import { blueprintThemeModule } from './theme/blueprintTheme';
import { blueprintComponentsModule } from './theme/blueprintComponents';

const { pathname, search, hash } = window.location;
if (pathname === '/' || pathname === '/my-teams') {
  window.history.replaceState(null, '', (pathname === '/' ? '/grouper' : '/settings') + search + hash);
}

export default createApp({
  features: [blueprintThemeModule, blueprintComponentsModule, navModule, portalMessages, profileSettings, profileCatalog],
});
