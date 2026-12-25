import type { ReactNode } from 'react'
import { Box } from '@mui/material'

export function CodeBlock({
  children,
  maxHeight,
}: {
  children: ReactNode
  maxHeight?: number | string
}) {
  return (
    <Box
      component="pre"
      sx={{
        m: 0,
        p: 2,
        maxHeight,
        overflowY: 'auto',
        overflowX: 'auto',
        bgcolor: '#0f172a',
        color: '#e2e8f0',
        borderRadius: 2,
        fontSize: 12.5,
        lineHeight: 1.7,
        fontFamily: 'Consolas, "Cascadia Code", monospace',
        whiteSpace: 'pre-wrap',
        overflowWrap: 'anywhere',
      }}
    >
      {children}
    </Box>
  )
}
