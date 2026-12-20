import { createFrontendModule } from '@backstage/frontend-plugin-api';
import { ThemeBlueprint } from '@backstage/plugin-app-react';
import { createUnifiedTheme, palettes, UnifiedThemeProvider } from '@backstage/theme';
import { Colors, Icon } from '@blueprintjs/core';
import './blueprintTheme.css';

function makeTheme(mode: 'light' | 'dark') {
  const dark = mode === 'dark';
  const border = dark ? Colors.DARK_GRAY5 : Colors.LIGHT_GRAY1;
  const link = dark ? Colors.BLUE5 : Colors.BLUE2;
  const theme = createUnifiedTheme({
    palette: {
      ...palettes[mode],
      background: {
        default: dark ? Colors.DARK_GRAY1 : Colors.LIGHT_GRAY5,
        paper: dark ? Colors.DARK_GRAY2 : Colors.WHITE,
      },
      text: {
        primary: dark ? Colors.LIGHT_GRAY5 : Colors.DARK_GRAY1,
        secondary: dark ? Colors.GRAY4 : Colors.GRAY1,
      },
      divider: border,
      border,
      primary: {
        main: dark ? Colors.BLUE3 : Colors.BLUE2,
        contrastText: Colors.WHITE,
      },
      link,
      linkHover: dark ? '#99c4ff' : Colors.BLUE1,
      navigation: {
        background: Colors.DARK_GRAY2,
        color: Colors.GRAY4,
        selectedColor: Colors.WHITE,
        indicator: Colors.BLUE5,
        navItem: { hoverBackground: Colors.DARK_GRAY4 },
        submenu: { background: Colors.DARK_GRAY3 },
      },
      pinSidebarButton: { icon: Colors.LIGHT_GRAY5, background: Colors.DARK_GRAY4 },
    },
  });

  return ThemeBlueprint.make({
    name: mode,
    params: {
      theme: {
        id: mode,
        title: dark ? 'Blueprint Dark' : 'Blueprint Light',
        variant: mode,
        icon: <Icon icon={dark ? 'moon' : 'flash'} />,
        Provider: ({ children }) => (
          <UnifiedThemeProvider theme={theme} themeName="blueprint">
            {children}
          </UnifiedThemeProvider>
        ),
      },
    },
  });
}

export const blueprintThemeModule = createFrontendModule({
  pluginId: 'app',
  extensions: [makeTheme('light'), makeTheme('dark')],
});
