import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { renderApp } from '../test/render'

describe('CasePage', () => {
  it('embeds the target platform case page and exposes evidence links', async () => {
    renderApp('/case')

    expect(
      await screen.findByRole('heading', { level: 1, name: '案例过程' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', {
        level: 2,
        name: '校园实验室设备预约与安全管理平台',
      }),
    ).toBeInTheDocument()
    expect(screen.getByTitle('校园实验室平台案例过程嵌入')).toHaveAttribute(
      'src',
      'http://127.0.0.1:5001/case',
    )
    expect(screen.getByRole('link', { name: '打开目标平台' })).toHaveAttribute(
      'href',
      'http://127.0.0.1:5001/',
    )
    expect(
      screen.getByRole('link', { name: '查看 M5 任务计划' }),
    ).toHaveAttribute('href', '/result/pe4cbe1b5104e4aa4b5d7f2961e72c74e')
    expect(document.title).toBe('案例过程 · SE Workflow Studio')
  })
})
