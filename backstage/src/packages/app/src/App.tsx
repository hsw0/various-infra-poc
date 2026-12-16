import { createApp } from '@backstage/frontend-defaults';
import { navModule } from './modules/nav';
import { blueprintThemeModule } from './theme/blueprintTheme';

export default createApp({
  features: [blueprintThemeModule, navModule],
});
