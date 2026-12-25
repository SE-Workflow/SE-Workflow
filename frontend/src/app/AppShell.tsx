import {
  AppBar,
  Box,
  Button,
  Container,
  Stack,
  Toolbar,
  Typography,
  useTheme,
} from '@mui/material'
import { Link as RouterLink, Outlet, useLocation } from 'react-router-dom'
import { isMigratedRoute } from './migratedRoutes'
import { NAV_ITEMS, type NavItem } from './navigation'

function NavButton({ item, active }: { item: NavItem; active: boolean }) {
  const sx = {
    position: 'relative',
    minWidth: 0,
    whiteSpace: 'nowrap',
    px: 1.25,
    color: active ? 'primary.main' : 'text.secondary',
    fontWeight: active ? 700 : 500,
    '&::after': active
      ? {
          content: '""',
          position: 'absolute',
          left: 12,
          right: 12,
          bottom: -1,
          height: 3,
          borderRadius: 3,
          bgcolor: 'primary.main',
        }
      : undefined,
  } as const

  if (isMigratedRoute(item.path)) {
    return (
      <Button component={RouterLink} to={item.path} size="small" sx={sx}>
        {item.label}
      </Button>
    )
  }

  return (
    <Button component="a" href={item.path} size="small" sx={sx}>
      {item.label}
    </Button>
  )
}

export function AppShell() {
  const location = useLocation()
  const theme = useTheme()

  return (
    <Box sx={{ minHeight: '100vh', bgcolor: 'background.default' }}>
      <AppBar
        position="static"
        color="transparent"
        elevation={0}
        sx={{
          bgcolor: 'background.paper',
          borderBottom: 1,
          borderColor: 'divider',
        }}
      >
        <Toolbar
          disableGutters
          sx={{
            minHeight: { md: 72 },
            gap: { xs: 1, md: 4 },
            flexWrap: { xs: 'wrap', md: 'nowrap' },
            py: { xs: 1, md: 0 },
            px: { xs: 2, md: 4 },
          }}
        >
          <Stack
            component={RouterLink}
            to="/"
            direction="row"
            spacing={1.25}
            sx={{
              color: 'text.primary',
              textDecoration: 'none',
              alignItems: 'center',
              flexShrink: 0,
            }}
          >
            <Box
              sx={{
                width: 34,
                height: 34,
                display: 'grid',
               placeItems: 'center',
                borderRadius: 2.5,
                bgcolor: 'primary.main',
                color: '#fff',
                fontSize: 18,
                fontWeight: 800,
                boxShadow: '0 5px 14px rgba(21, 101, 192, .25)',
              }}
            >
              S
            </Box>
            <Box>
              <Typography sx={{ fontSize: 18, fontWeight: 700, lineHeight: 1.2 }}>
                SE Workflow Studio
              </Typography>
              <Typography
                sx={{
                  fontSize: 10,
                  fontWeight: 500,
                  letterSpacing: 1.6,
                  color: 'text.secondary',
                }}
              >
                LOCAL WORKSPACE
              </Typography>
            </Box>
          </Stack>

          <Stack
            component="nav"
            aria-label="主导航"
            direction="row"
            spacing={0.5}
            useFlexGap
            sx={{
              alignItems: 'center',
              flexWrap: 'wrap',
              order: { xs: 1, md: 0 },
              width: { xs: '100%', md: 'auto' },
            }}
          >
            {NAV_ITEMS.map((item) => {
              const active = item.isActive(location.pathname)
              return <NavButton key={item.path} item={item} active={active} />
            })}
          </Stack>

          <Stack
            direction="row"
            spacing={1}
            sx={{ ml: 'auto', alignItems: 'center', flexShrink: 0 }}
          >
            <Box
              id="page-actions-slot"
              sx={{ display: 'flex', alignItems: 'center' }}
            />
            <Box
              sx={{
                width: 7,
                height: 7,
                borderRadius: '50%',
                bgcolor: 'success.main',
                boxShadow: '0 0 0 3px rgba(46, 125, 50, .12)',
              }}
            />
            <Typography variant="body2" color="text.secondary">
              本地运行
            </Typography>
          </Stack>
        </Toolbar>
      </AppBar>

      <Container
        maxWidth="xl"
        sx={{
          px: { xs: 2, md: 4 },
          py: { xs: 4, md: 5 },
          [theme.breakpoints.down('md')]: {
            px: 2,
          },
        }}
      >
        <Outlet />
      </Container>
    </Box>
  )
}
