import { useEffect, useRef } from 'react'
import {
  Box,
  Button,
  Chip,
  Stack,
  TextField,
  Typography,
} from '@mui/material'
import {
  IDEA_FIELDS,
  dataChoicePayload,
  ideaQuestions,
  prettyHtml,
  questionId,
  type ClarificationDraft,
  type DataAssetRecord,
  type DataChoiceAction,
  type DataNeedRecord,
} from './helpers'
import { DataNeedsPanel } from './DataNeedsPanel'

interface Props {
  article: any
  canClarify: boolean
  core: boolean
  draft: ClarificationDraft | null
  openQuestions: Set<string>
  onOpenQuestion: (id: string) => void
  onAnswer: (id: string, value: string) => void
  onDataChoice: (needId: string, action: DataChoiceAction) => void
  onDataUpload: (needId: string, file: File) => void
  uploadingData: string | null
  onSubmit: () => void
  submitting: boolean
}

export function RequirementIdeaDetail({
  article,
  canClarify,
  draft,
  openQuestions,
  onOpenQuestion,
  onAnswer,
  onDataChoice,
  onDataUpload,
  uploadingData,
  onSubmit,
  submitting,
}: Props) {
  const brief = article.brief || {}
  const dataNeeds = (article.data_needs || []) as DataNeedRecord[]
  const dataAssets = (article.data_assets || []) as DataAssetRecord[]
  const rows = ideaQuestions(brief)
  const focusRef = useRef<string | null>(null)
  const facts = Object.entries(brief.fields || {}).filter(
    ([, values]) => Array.isArray(values) && values.length,
  ) as Array<[string, any[]]>
  const assumptions = [...new Set(brief.assumptions || [])]
  const reviewed = (article.supplements || []).length
  const title = canClarify
    ? reviewed
      ? '仍待确认或补充'
      : '请确认或补充'
    : '此版本记录的待确认事项'
  const answered = draft
    ? [...draft.answers.values()].filter((answer) => answer.trim()).length
    : 0
  const total = draft
    ? draft.rows.reduce((sum, row) => sum + row.questions.length, 0)
    : 0
  const dataChoiceCount = draft ? dataChoicePayload(draft).length : 0
  const canSubmit = answered > 0 || dataChoiceCount > 0

  useEffect(() => {
    if (!focusRef.current) return
    const target = document.getElementById(`draft-${focusRef.current}`)
    target?.focus()
    focusRef.current = null
  }, [openQuestions])

  return (
    <Box className="idea-confirmations" aria-labelledby="idea-confirmations-title">
      <Typography variant="h6" component="h3" id="idea-confirmations-title">
        {title}
        {rows.length ? `（${rows.length} 类）` : ''}
      </Typography>

      <DataNeedsPanel
        needs={dataNeeds}
        assets={dataAssets}
        draft={draft}
        canClarify={canClarify}
        uploading={uploadingData}
        onChoose={onDataChoice}
        onUpload={onDataUpload}
      />

      {rows.length ? (
        <Box
          component="ul"
          sx={{
            listStyle: 'none',
            p: 0,
            m: '12px 0 0',
            display: 'grid',
            gap: 2,
          }}
        >
          {rows.map((row) => (
            <Box
              component="li"
              key={row.field}
              className="idea-question"
              sx={{
                p: 2,
                border: 1,
                borderColor: 'divider',
                borderRadius: 2,
                bgcolor: 'background.paper',
              }}
            >
              <Stack
                direction="row"
                spacing={1}
                sx={{ alignItems: 'center', flexWrap: 'wrap', mb: 1 }}
              >
                <Typography component="strong" sx={{ fontWeight: 700 }}>
                  {IDEA_FIELDS[row.field] || row.field}
                </Typography>
                {row.blockers.map((blocker) => (
                  <Chip
                    key={blocker}
                    className="idea-blocker"
                    label={blocker}
                    size="small"
                    color="warning"
                    variant="outlined"
                  />
                ))}
              </Stack>

              {row.questions.map((question, index) => {
                const id = questionId(row.field, index)
                const open = openQuestions.has(id) || Boolean(draft?.answers.has(id))
                return (
                  <Box key={id} className="idea-prompt" sx={{ mt: 1.5 }}>
                    <Typography id={`prompt-${id}`}>{question.text}</Typography>
                    {question.examples.map((example, exampleIndex) => (
                      <Typography
                        key={exampleIndex}
                        id={`example-${id}-${exampleIndex}`}
                        variant="body2"
                        color="text.secondary"
                      >
                        {example}
                      </Typography>
                    ))}
                    {draft && !open && (
                      <Button
                        size="small"
                        variant="text"
                        onClick={() => {
                          focusRef.current = id
                          onOpenQuestion(id)
                        }}
                        sx={{ mt: 0.5 }}
                      >
                        回答这项
                      </Button>
                    )}
                    {draft && open && (
                      <TextField
                        id={`draft-${id}`}
                        label="你的补充"
                        value={draft.answers.get(id) || ''}
                        onChange={(event) => onAnswer(id, event.target.value)}
                        multiline
                        minRows={3}
                        fullWidth
                        slotProps={{ htmlInput: { maxLength: 20000 } }}
                        aria-describedby={`prompt-${id}`}
                        sx={{ mt: 1 }}
                      />
                    )}
                  </Box>
                )
              })}

              {row.context.length > 0 && (
                <Box component="details" sx={{ mt: 1 }}>
                  <summary style={{ cursor: 'pointer' }}>查看相关疑点</summary>
                  <Box
                    sx={{ mt: 1, color: 'text.secondary' }}
                    dangerouslySetInnerHTML={{
                      __html: prettyHtml(row.context),
                    }}
                  />
                </Box>
              )}
            </Box>
          ))}
        </Box>
      ) : !dataNeeds.length ? (
        <Typography color="text.secondary" sx={{ mt: 1.5 }}>
          这一版没有列出待确认事项。
        </Typography>
      ) : null}

      {draft && (
        <Stack
          direction="row"
          spacing={2}
          sx={{ mt: 2, alignItems: 'center', flexWrap: 'wrap' }}
        >
          <Typography variant="body2" color="text.secondary" role="status">
            {total > 0 && `已填写 ${answered} / ${total} 项`}
            {total > 0 && dataChoiceCount > 0 && '；'}
            {dataChoiceCount > 0 && `已选择 ${dataChoiceCount} 项数据来源`}
          </Typography>
          <Button
            variant="contained"
            onClick={onSubmit}
            disabled={submitting || !canSubmit}
          >
            汇总提交补充
          </Button>
        </Stack>
      )}

      {assumptions.length > 0 && (
        <Box component="details" sx={{ mt: 2 }}>
          <summary style={{ cursor: 'pointer' }}>
            模型暂用的假设（{assumptions.length}）
          </summary>
          <Box
            sx={{ mt: 1 }}
            dangerouslySetInnerHTML={{ __html: prettyHtml(assumptions) }}
          />
        </Box>
      )}

      <Box component="details" sx={{ mt: 1.5 }}>
        <summary style={{ cursor: 'pointer' }}>用户原文与已确认事实</summary>
        <Typography sx={{ mt: 1 }}>{article.raw_idea}</Typography>
        {facts.length > 0 && (
          <Box component="dl" sx={{ mt: 1.5 }}>
            {facts.map(([field, values]) => (
              <Box key={field} sx={{ mb: 1 }}>
                <Typography component="dt" sx={{ fontWeight: 650 }}>
                  {IDEA_FIELDS[field] || field}
                </Typography>
                <Box component="dd" sx={{ m: 0, pl: 2 }}>
                  <Box component="ul" sx={{ m: 0, pl: 2 }}>
                    {values.map((fact, index) => (
                      <li key={index}>
                        {fact.value}
                        {fact.quote && (
                          <Typography
                            component="small"
                            variant="caption"
                            color="text.secondary"
                            sx={{ ml: 1 }}
                          >
                            原文 {fact.quote}
                          </Typography>
                        )}
                      </li>
                    ))}
                  </Box>
                </Box>
              </Box>
            ))}
          </Box>
        )}
      </Box>

      {article.ruling?.note && (
        <Typography variant="body2" sx={{ mt: 1.5 }}>
          <strong>人工裁决</strong> {article.ruling.note}
        </Typography>
      )}
    </Box>
  )
}
