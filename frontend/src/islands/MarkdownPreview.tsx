import { Box, Typography } from '@mui/material'
import type { ReactNode } from 'react'

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  return text
    .split(/(\*\*.+?\*\*|`[^`]+`)/g)
    .map((part, index) => {
      const key = `${keyPrefix}-inline-${index}`
      if (part.startsWith('**') && part.endsWith('**') && part.length >= 4) {
        return <strong key={key}>{part.slice(2, -2)}</strong>
      }
      if (part.startsWith('`') && part.endsWith('`') && part.length >= 3) {
        return (
          <Box
            component="code"
            key={key}
            sx={{
              px: 0.5,
              py: 0.1,
              borderRadius: 1,
              bgcolor: 'action.hover',
              fontFamily: 'Consolas, "SFMono-Regular", Menlo, monospace',
              fontSize: '0.92em',
            }}
          >
            {part.slice(1, -1)}
          </Box>
        )
      }
      return part
    })
}

const HEADING_SIZES = {
  1: { fontSize: 22, fontWeight: 700, mt: 0, mb: 1.5 },
  2: {
    fontSize: 18,
    fontWeight: 700,
    mt: 2.25,
    mb: 1,
    pb: 0.5,
    borderBottom: '1px solid',
    borderColor: 'divider',
  },
  3: { fontSize: 15.5, fontWeight: 700, mt: 2, mb: 0.75 },
  4: { fontSize: 13.5, fontWeight: 700, mt: 1.5, mb: 0.5 },
} as const

export function MarkdownPreview({ markdown }: { markdown: string }) {
  const lines = String(markdown || '').split(/\r?\n/)
  const blocks: ReactNode[] = []
  let listItems: string[] | null = null
  let codeLines: string[] | null = null
  let blockKey = 0

  function flushList() {
    if (!listItems) return
    blocks.push(
      <Box
        component="ul"
        key={`list-${blockKey++}`}
        sx={{ m: '5px 0 9px', pl: 2.5 }}
      >
        {listItems.map((item, index) => (
          <Box component="li" key={`list-item-${index}`} sx={{ my: 0.25 }}>
            {renderInline(item, `list-${blockKey}-${index}`)}
          </Box>
        ))}
      </Box>,
    )
    listItems = null
  }

  for (const line of lines) {
    if (/^```/.test(line.trim())) {
      flushList()
      if (codeLines) {
        blocks.push(
          <Box
            component="pre"
            key={`code-${blockKey++}`}
            sx={{
              p: 1.5,
              borderRadius: 1.5,
              bgcolor: '#0f172a',
              color: '#cbd5e1',
              overflow: 'auto',
              fontSize: 12.5,
              lineHeight: 1.65,
            }}
          >
            <code>{codeLines.join('\n')}</code>
          </Box>,
        )
        codeLines = null
      } else {
        codeLines = []
      }
      continue
    }
    if (codeLines) {
      codeLines.push(line)
      continue
    }

    const heading = /^(#{1,4})\s+(.*)$/.exec(line)
    if (heading) {
      flushList()
      const level = heading[1].length as 1 | 2 | 3 | 4
      blocks.push(
        <Box
          component={`h${level}`}
          key={`heading-${blockKey++}`}
          sx={{
            ...HEADING_SIZES[level],
            color: level === 4 ? 'primary.main' : 'text.primary',
            fontSize: HEADING_SIZES[level].fontSize,
            lineHeight: 1.35,
          }}
        >
          {renderInline(heading[2], `heading-${blockKey}`)}
        </Box>,
      )
      continue
    }

    if (/^\s*[-*]\s+/.test(line)) {
      if (!listItems) listItems = []
      listItems.push(line.replace(/^\s*[-*]\s+/, ''))
      continue
    }
    if (/^\s*\d+\.\s+/.test(line)) {
      flushList()
      blocks.push(
        <Typography
          key={`numbered-${blockKey++}`}
          component="p"
          variant="body2"
          sx={{ m: '5px 0', pl: 0.5, lineHeight: 1.75 }}
        >
          {renderInline(line.trim(), `numbered-${blockKey}`)}
        </Typography>,
      )
      continue
    }
    if (!line.trim()) {
      flushList()
      continue
    }

    flushList()
    blocks.push(
      <Typography
        key={`paragraph-${blockKey++}`}
        component="p"
        variant="body2"
        sx={{ m: '5px 0', lineHeight: 1.75 }}
      >
        {renderInline(line, `paragraph-${blockKey}`)}
      </Typography>,
    )
  }

  if (codeLines) {
    blocks.push(
      <Box
        component="pre"
        key={`code-${blockKey++}`}
        sx={{
          p: 1.5,
          borderRadius: 1.5,
          bgcolor: '#0f172a',
          color: '#cbd5e1',
          overflow: 'auto',
          fontSize: 12.5,
          lineHeight: 1.65,
        }}
      >
        <code>{codeLines.join('\n')}</code>
      </Box>,
    )
  }
  flushList()

  return (
    <Box
      className="orchestration-document-preview"
      sx={{
        '& h1, & h2, & h3, & h4': { fontFamily: 'inherit' },
        '& p': { margin: '5px 0' },
      }}
    >
      {blocks}
    </Box>
  )
}
