import { describe, expect, it } from 'vitest'
import {
  clarificationNote,
  dataChoiceNote,
  dataChoicePayload,
  ideaQuestions,
  pendingDataNeeds,
} from './helpers'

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

  it('builds data choice payloads and notes for unresolved needs', () => {
    const needs = [
      {
        need_id: 'DN-001', name: '图书目录', necessity: 'required', status: 'pending',
      },
      {
        need_id: 'DN-002', name: '可选目录', necessity: 'optional', status: 'pending',
      },
    ]
    const draft = {
      key: 'gate',
      rows: [],
      answers: new Map<string, string>(),
      dataChoices: {
        'DN-001': { action: 'provide' as const, input_id: 'book-file', name: 'books.txt' },
      },
    }
    expect(pendingDataNeeds(needs)).toHaveLength(1)
    expect(dataChoicePayload(draft)).toEqual([
      { need_id: 'DN-001', action: 'provide', input_id: 'book-file' },
    ])
    expect(dataChoiceNote(needs, draft.dataChoices)).toBe(
      '运行数据「图书目录」：上传真实数据：books.txt',
    )
  })
})
