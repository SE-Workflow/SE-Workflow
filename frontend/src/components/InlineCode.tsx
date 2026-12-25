import type { ReactNode } from 'react'
import { Box } from '@mui/material'

export function InlineCode({ children }: { children: ReactNode }) {
  return (
    <Box
      component="code"
      sx={{
        px: 0.6,
        py: 0.2,
        borderRadius: 1,
        bgcolor: 'rgba(21, 101, 192, .08)',
        color: 'primary.dark',
        fontFamily: 'Consolas, "Cascadia Code", monospace',
        fontSize: '0.88em',
        overflowWrap: 'anywhere',
      }}
    >
      {children}
    </Box>
  )
}
