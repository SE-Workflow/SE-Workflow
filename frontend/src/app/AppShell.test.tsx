import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { renderApp } from '../test/render'

describe('AppShell', () => {
  it('renders the current navigation order and workbench placeholder', async () => {
    renderApp('/')

    expect(
      await screen.findByRole('heading', { level: 1, name: '工作台' }),
    ).toBeInTheDocument()

    for (const label of ['工作台', '需求与规格', '任务与编排', '测试与质量', '设置']) {
      expect(screen.getByRole('link', { name: label })).toBeInTheDocument()
    }
    expect(screen.getByText('本地运行')).toBeInTheDocument()
  })

  it('renders a migrated route placeholder without changing the URL', async () => {
    const { router } = renderApp('/settings')

    expect(
      await screen.findByRole('heading', { level: 1, name: '设置' }),
    ).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/settings')
  })
})
