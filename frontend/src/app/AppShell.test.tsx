import { ThemeProvider } from '@mui/material'
import { render, screen } from '@testing-library/react'
import { RouterProvider, createMemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { AppShell } from './AppShell'
import { theme } from '../theme'

function renderShell() {
  const router = createMemoryRouter(
    [
      {
        element: <AppShell />,
        children: [{ index: true, element: <div>测试内容</div> }],
      },
    ],
    { initialEntries: ['/'] },
  )

  return render(
    <ThemeProvider theme={theme}>
      <RouterProvider router={router} />
    </ThemeProvider>,
  )
}

describe('AppShell', () => {
  it('renders the configured navigation order and content outlet', () => {
    renderShell()

    for (const label of [
      '工作台',
      '需求与规格',
      '任务与编排',
      '案例过程',
      '测试与质量',
      '设置',
    ]) {
      expect(screen.getByRole('link', { name: label })).toBeInTheDocument()
    }
    expect(screen.getByText('本地运行')).toBeInTheDocument()
    expect(screen.getByText('测试内容')).toBeInTheDocument()
  })
})
