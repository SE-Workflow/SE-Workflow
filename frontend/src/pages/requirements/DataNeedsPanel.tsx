import { Box, Button, Chip, Stack, Typography } from '@mui/material'
import {
  DATA_CHOICE_LABELS,
  DATA_NEED_NECESSITY_LABELS,
  dataNeedStatusLabel,
  type ClarificationDraft,
  type DataAssetRecord,
  type DataChoiceAction,
  type DataNeedRecord,
} from './helpers'

interface Props {
  needs: DataNeedRecord[]
  assets: DataAssetRecord[]
  draft: ClarificationDraft | null
  canClarify: boolean
  uploading: string | null
  onChoose: (needId: string, action: DataChoiceAction) => void
  onUpload: (needId: string, file: File) => void
}

function choiceLabel(need: DataNeedRecord, draft: ClarificationDraft | null) {
  const choice = draft?.dataChoices?.[need.need_id]
  if (!choice) return ''
  const label = DATA_CHOICE_LABELS[choice.action] || choice.action
  return choice.action === 'provide' && choice.name ? `${label}：${choice.name}` : label
}

export function DataNeedsPanel({
  needs,
  assets: allAssets,
  draft,
  canClarify,
  uploading,
  onChoose,
  onUpload,
}: Props) {
  const assets = allAssets || []
  if (!needs?.length && !assets.length) return null
  const extraAssets = assets.filter((asset) => !asset.need_id)

  return (
    <Box className="idea-data-needs" sx={{ mt: 2 }}>
      {needs?.length > 0 && (
        <>
          <Typography component="h4" variant="subtitle1" sx={{ fontWeight: 650 }}>
            运行数据需求
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5, lineHeight: 1.7 }}>
            工作流会从想法中判断系统是否需要一批已有数据。真实数据会随设计交接；示例数据仅用于演示，我会明确标注。
          </Typography>
          <Stack spacing={1.5} sx={{ mt: 1.5 }}>
            {needs.map((need) => {
              const pending =
                (need.status || 'pending') === 'pending' &&
                ['required', 'uncertain'].includes(need.necessity || 'uncertain')
              const chosen = choiceLabel(need, draft)
              const asset = assets.find((item) => item.need_id === need.need_id)
              const fields = (need.fields || []).join('、')
              return (
                <Box
                  key={need.need_id}
                  className="idea-data-need"
                  sx={{ p: 1.5, border: 1, borderColor: 'divider', borderRadius: 2, bgcolor: 'background.paper' }}
                >
                  <Stack direction="row" spacing={1} useFlexGap sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
                    <Typography component="strong" sx={{ fontWeight: 700 }}>
                      {need.name}
                    </Typography>
                    <Chip
                      size="small"
                      variant="outlined"
                      label={DATA_NEED_NECESSITY_LABELS[need.necessity || 'uncertain'] || need.necessity}
                    />
                    <Chip
                      size="small"
                      color={need.status === 'provided' ? 'success' : need.status === 'generated' ? 'info' : 'default'}
                      label={dataNeedStatusLabel(need)}
                    />
                  </Stack>
                  <Typography variant="body2" color="text.secondary" sx={{ mt: 1, lineHeight: 1.7 }}>
                    {need.purpose}
                    {fields ? ` · 字段：${fields}` : ''}
                  </Typography>
                  {need.evidence && (
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                      判断依据：{need.evidence}
                    </Typography>
                  )}
                  {need.status === 'generated' && (
                    <Typography variant="body2" color="info.main" sx={{ mt: 0.75 }}>
                      这是生成的示例数据，不是真实业务数据。
                    </Typography>
                  )}
                  {asset && (
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 0.75 }}>
                      数据文件：{asset.name || need.provided_file} · {asset.rows || 0} 条记录
                    </Typography>
                  )}
                  {chosen && (
                    <Typography variant="body2" color="primary.main" sx={{ mt: 0.75 }} role="status">
                      已选择：{chosen}（提交后生效）
                    </Typography>
                  )}
                  {canClarify && pending && (
                    <Stack direction="row" spacing={1} useFlexGap sx={{ mt: 1.25, flexWrap: 'wrap' }}>
                      <Button
                        size="small"
                        variant="outlined"
                        component="label"
                        disabled={uploading === need.need_id}
                        sx={{ cursor: 'pointer' }}
                      >
                        {uploading === need.need_id ? '正在上传…' : '上传真实数据'}
                        <input
                          type="file"
                          hidden
                          accept=".md,.txt,.csv,.tsv,.json,.docx,.pdf"
                          onChange={(event) => {
                            const file = event.target.files?.[0]
                            event.target.value = ''
                            if (file) onUpload(need.need_id, file)
                          }}
                        />
                      </Button>
                      <Button
                        size="small"
                        variant="outlined"
                        disabled={uploading === need.need_id || !need.fields?.length}
                        title={!need.fields?.length ? '该数据缺少字段，暂时不能生成示例数据' : undefined}
                        onClick={() => onChoose(need.need_id, 'generate')}
                      >
                        生成示例数据
                      </Button>
                      <Button
                        size="small"
                        variant="outlined"
                        disabled={uploading === need.need_id}
                        onClick={() => onChoose(need.need_id, 'skip')}
                      >
                        暂不提供
                      </Button>
                      {need.necessity === 'uncertain' && (
                        <Button
                          size="small"
                          variant="outlined"
                          disabled={uploading === need.need_id}
                          onClick={() => onChoose(need.need_id, 'not_needed')}
                        >
                          不需要，运行时处理
                        </Button>
                      )}
                    </Stack>
                  )}
                </Box>
              )
            })}
          </Stack>
        </>
      )}

      {extraAssets.length > 0 && (
        <Box sx={{ mt: 2 }}>
          <Typography component="h4" variant="subtitle2" sx={{ fontWeight: 650 }}>
            已导入的初始数据
          </Typography>
          <Stack spacing={0.5} sx={{ mt: 0.75 }}>
            {extraAssets.map((asset) => (
              <Typography key={asset.asset_id} variant="body2" color="text.secondary">
                {asset.name} · {asset.rows || 0} 条记录
                {asset.origin === 'generated' ? ' · 生成的示例数据' : ' · 真实数据'}
              </Typography>
            ))}
          </Stack>
        </Box>
      )}
    </Box>
  )
}
