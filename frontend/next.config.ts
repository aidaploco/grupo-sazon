import type { NextConfig } from 'next'

const nextConfig: NextConfig = {
  output: 'standalone',
  poweredByHeader: false,
  agentRules: false, // do not write an AGENTS.md into the repo during `next dev`
}

export default nextConfig
