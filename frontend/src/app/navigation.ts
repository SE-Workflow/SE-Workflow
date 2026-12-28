export type NavItem = {
  label: string
  path: string
  isActive: (pathname: string) => boolean
}

export const NAV_ITEMS: NavItem[] = [
  {
    label: '工作台',
    path: '/',
    isActive: (pathname) => pathname === '/',
  },
  {
    label: '需求与规格',
    path: '/requirements',
    isActive: (pathname) => pathname.startsWith('/requirements'),
  },
  {
    label: '任务与编排',
    path: '/tools/planner',
    isActive: (pathname) =>
      pathname.startsWith('/tools/planner') ||
      pathname.startsWith('/tools/decomposition') ||
      pathname.startsWith('/result'),
  },
  {
    label: '案例过程',
    path: '/case',
    isActive: (pathname) => pathname.startsWith('/case'),
  },
  {
    label: '测试与质量',
    path: '/testing',
    isActive: (pathname) => pathname.startsWith('/testing'),
  },
  {
    label: '设置',
    path: '/settings',
    isActive: (pathname) => pathname.startsWith('/settings'),
  },
]
