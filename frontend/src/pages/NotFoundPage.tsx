import { Box, Button, Card, CardContent, Chip, Typography } from '@mui/material'

export function NotFoundPage() {
  return (
    <Box sx={{ maxWidth: 760 }}>
      <Chip label="404" color="primary" variant="outlined" />
      <Typography component="h1" variant="h3" sx={{ mt: 2, fontWeight: 650 }}>
        页面不存在
      </Typography>
      <Typography
        color="text.secondary"
        sx={{ mt: 1.5, fontSize: 15, lineHeight: 1.8 }}
      >
        没有找到这个地址。可以返回工作台，或使用顶部导航继续。
      </Typography>
      <Card sx={{ mt: 3 }}>
        <CardContent>
          <Button component="a" href="/" variant="contained">
            返回工作台
          </Button>
        </CardContent>
      </Card>
    </Box>
  )
}
