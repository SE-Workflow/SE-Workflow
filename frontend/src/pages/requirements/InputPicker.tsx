import { useState } from 'react'
import { Alert, Box, Button, Chip, LinearProgress, Stack, TextField, Typography } from '@mui/material'
import { uploadRequirementInput, type RequirementInput } from '../../api/requirements'

const MB = 1024 * 1024

// Filter before transferring file contents. The server independently checks every path.
function included(file: File) {
  const path = file.webkitRelativePath.toLowerCase().split('/').slice(1)
  const name = path.at(-1) || ''
  return file.size <= MB && !path.some((part) =>
    part.startsWith('.') ||
    /^(node_modules|vendor|dist|target|build|coverage|__pycache__|venv|env|out|cache|logs|keys|tmp|data|workspaces)$/.test(part) ||
    /secret|credential|passwd|password|private|token|api[-_]?key|id_rsa|keystore|^config\.|^settings\./.test(part),
  ) && !/\.min\.(js|css)$/.test(name) && (
    /\.(py|tsx?|jsx?|mjs|vue|java|kt|go|rs|cpp|c|h|cs|php|rb|swift|dart|html|css|sql|prisma|txt|md|rst|markdown)$/.test(name) ||
    /^(package\.json|pyproject\.toml|pom\.xml|cargo\.toml|go\.mod|openapi\.ya?ml|openapi\.json|swagger\.json|dockerfile)$/.test(name)
  )
}

function directoryBatches(files: File[]) {
  const selected = files.filter(included)
  if (!selected.length) throw new Error('目录中没有可分析的源码或文档。')
  if (selected.length > 5000) throw new Error('目录超过 5000 个可分析文件，请按模块选择。')
  const batches: File[][] = []
  let size = 0
  for (const file of selected) {
    if (!batches.length || size + file.size > 6 * MB || batches[batches.length - 1].length >= 300) {
      batches.push([])
      size = 0
    }
    batches[batches.length - 1].push(file)
    size += file.size
  }
  return batches
}

interface Props {
  inputs: RequirementInput[]
  onChange: (inputs: RequirementInput[]) => void
  setUploading: (active: boolean) => void
  disabled: boolean
  model: boolean
}

export function InputPicker({ inputs, onChange, setUploading, disabled, model }: Props) {
  const [progress, setProgress] = useState('')
  const [error, setError] = useState('')
  const [commit, setCommit] = useState('')
  const project = inputs.find((item) => item.source === 'directory' || item.source === 'zip')
  const documents = inputs.filter((item) => item.source === 'document')

  async function upload(kind: RequirementInput['source'], files: File[]) {
    if (disabled || !files.length) return
    setError('')
    setUploading(true)
    try {
      if (kind === 'document') {
        if (documents.length + files.length > 10) throw new Error('最多可选择 10 份文档。')
        const next = [...inputs]
        for (const file of files) {
          setProgress('正在解析 ' + file.name)
          const body = new FormData()
          body.append('file', file)
          const ref = await uploadRequirementInput('documents', body)
          if (next.some((item) => item.source === 'document' && item.sha256 === ref.sha256)) {
            throw new Error('已添加相同内容的文档。')
          }
          next.push(ref)
          onChange([...next])
        }
      } else {
        const batches = kind === 'directory' ? directoryBatches(files) : [files]
        let ref: RequirementInput | undefined
        for (const [index, batch] of batches.entries()) {
          setProgress(`正在只读分析项目 · 第 ${index + 1} / ${batches.length} 批`)
          const body = new FormData()
          if (commit.trim()) body.append('commit', commit.trim())
          if (ref) body.append('previous_id', ref.input_id)
          for (const file of batch) {
            if (kind === 'directory') body.append('files', file, file.webkitRelativePath)
            else body.append('file', file)
          }
          ref = await uploadRequirementInput('projects', body)
        }
        if (ref) onChange([...documents, ref])
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '导入失败，请检查文件。')
    } finally {
      setProgress('')
      setUploading(false)
    }
  }

  return (
    <Stack spacing={1.25} sx={{ mt: 2 }}>
      <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
        {(['document', 'directory', 'zip'] as const).map((kind) => (
          <Button key={kind} variant="outlined" size="small" component="label"
            disabled={disabled || (kind !== 'document' && !!project)}>
            {{ document: '添加资料', directory: '选择项目目录', zip: '导入项目 ZIP' }[kind]}
            <input type="file" hidden multiple={kind !== 'zip'}
              disabled={disabled || (kind !== 'document' && !!project)}
              ref={(node) => { if (node && kind === 'directory') node.webkitdirectory = true }}
              accept={kind === 'document' ? '.md,.markdown,.txt,.csv,.tsv,.json,.docx,.pdf' : kind === 'zip' ? '.zip' : undefined}
              onChange={(event) => {
                const files = Array.from(event.target.files || [])
                event.target.value = ''
                void upload(kind, files)
              }} />
          </Button>
        ))}
      </Stack>
      <Typography variant="body2" color="text.secondary">
        支持 MD、TXT、CSV、TSV、JSON、DOCX、PDF，每份最多 4 MiB。工作流会根据想法和文件内容区分需求资料与初始数据。
        目录分批读取，ZIP 请求上限 8 MiB。只分析项目结构，不运行代码。请先移除敏感资料。
        {model && '真实模型将收到需求资料片段、提取的事实、数据摘要和项目结构摘要。'}
      </Typography>
      {!project && <Box component="details">
        <summary>指定项目基线提交（可选）</summary>
        <TextField label="完整提交哈希" size="small" fullWidth sx={{ mt: 1 }}
          value={commit} disabled={disabled} onChange={(event) => setCommit(event.target.value)}
          helperText="选择项目之前填写。未提供时使用文件清单指纹标识基线。" />
      </Box>}
      {progress && <Box role="status"><Typography variant="body2">{progress}</Typography><LinearProgress /></Box>}
      {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
      {inputs.length > 0 && <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
        {inputs.map((item) => (
          <Chip key={item.input_id} disabled={disabled} sx={{ maxWidth: '100%' }}
            label={item.name + (item.source === 'document' ? ` · ${item.characters} 字` : ' · 已有项目')}
            onDelete={() => onChange(inputs.filter((entry) => entry !== item))} />
        ))}
      </Stack>}
      {project && <Alert severity="info" sx={{ overflowWrap: 'anywhere', minWidth: 0 }}>
        {project.baseline?.map((line) => <div key={line}>{line}</div>)}
      </Alert>}
    </Stack>
  )
}
