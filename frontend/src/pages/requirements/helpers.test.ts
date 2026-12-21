import { describe, expect, it } from 'vitest'
import { clarificationNote, ideaQuestions } from './helpers'

describe('idea clarification helpers', () => {
  it('deduplicates repeated question text', () => {
    const rows = ideaQuestions({
      questions: { scope: '范围是什么？范围是什么？' },
      pending_items: [],
    })
    expect(rows).toHaveLength(1)
    expect(rows[0].questions.map((item) => item.text)).toEqual(['范围是什么？'])
  })

  it('keeps the clarification note compact without question echoes', () => {
    const note = clarificationNote(
      [{ field: 'scope', question: '范围是什么？', answer: '只支持借阅' }],
      '',
    )
    expect(note).toBe('范围：只支持借阅')
    expect(note).not.toContain('对应的提问')
  })
})
