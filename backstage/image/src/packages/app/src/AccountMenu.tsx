import { useEffect, useState } from 'react';
import { errorApiRef, identityApiRef, useApi } from '@backstage/frontend-plugin-api';
import { useSidebarOpenState } from '@backstage/core-components';
import { Button, Classes, Menu, MenuDivider, MenuItem, Popover } from '@blueprintjs/core';
import { useTheme } from '@material-ui/core/styles';
import './accountMenu.css';

export function AccountMenu() {
  const { isOpen } = useSidebarOpenState();
  const theme = useTheme();
  const identity = useApi(identityApiRef);
  const errors = useApi(errorApiRef);
  const [profile, setProfile] = useState<Awaited<ReturnType<typeof identity.getProfileInfo>>>();
  useEffect(() => {
    let mounted = true;
    identity.getProfileInfo().then(value => { if (mounted) setProfile(value); }, error => errors.post(error));
    return () => { mounted = false; };
  }, [identity, errors]);
  const name = profile?.displayName || profile?.email || '내 계정';
  const label = '내 계정: ' + name;
  return (
    <Popover fill minimal placement="top-start" shouldReturnFocusOnClose
      className={theme.palette.type === 'dark' ? Classes.DARK : undefined}
      content={
        <Menu id="account-menu" className="portal-account-menu" aria-label="내 계정">
          <MenuDivider title={<>
            <span>{name}</span>
            {profile?.email && profile.email !== name && <small>{profile.email}</small>}
          </>} />
          <MenuItem icon="log-out" text="로그아웃"
            onClick={() => identity.signOut().catch(error => errors.post(error))} />
        </Menu>
      }>
      <Button className="portal-account-trigger" variant="minimal" title={label} aria-label={label}
        ellipsizeText text={isOpen ? name : undefined} endIcon={isOpen ? 'chevron-up' : undefined}
        icon={<span className="portal-account-avatar" aria-hidden="true">
          {name.charAt(0)}
          {profile?.picture && <img key={profile.picture} src={profile.picture} alt=""
            onError={event => { event.currentTarget.hidden = true; }} />}
        </span>} />
    </Popover>
  );
}
