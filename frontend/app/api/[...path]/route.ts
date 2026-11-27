import { NextRequest, NextResponse } from 'next/server'
import { buildTarget } from '@/lib/proxy'

export const dynamic = 'force-dynamic'

// A turn can take up to the agent's own 8 s limit plus a retry; this is the outer bound.
const TIMEOUT_MS = 30_000

async function proxy(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params
  const base = process.env.API_BASE_URL ?? 'http://127.0.0.1:8000'
  const target = buildTarget(base, path, req.nextUrl.search)
  if (!target) return NextResponse.json({ error: 'bad path' }, { status: 400 })

  const hasBody = req.method === 'POST'
  try {
    const upstream = await fetch(target, {
      method: req.method,
      // Only what the API needs: no cookies or auth headers are passed along.
      headers: { 'Content-Type': 'application/json', 'x-request-id': req.headers.get('x-request-id') ?? '' },
      body: hasBody ? await req.text() : undefined,
      cache: 'no-store',
      signal: AbortSignal.timeout(TIMEOUT_MS),
    })
    return new NextResponse(await upstream.text(), {
      status: upstream.status,
      headers: { 'Content-Type': upstream.headers.get('content-type') ?? 'application/json' },
    })
  } catch {
    return NextResponse.json({ error: 'The screening service is not reachable.' }, { status: 502 })
  }
}

export const GET = proxy
export const POST = proxy
export const DELETE = proxy
