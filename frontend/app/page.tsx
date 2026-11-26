import { headers } from 'next/headers'
import Start from '@/components/Start'
import type { Lang } from '@/lib/i18n'

// Read per request: the opening's language comes from the link (?lang=en) or, without one, the
// browser's Accept-Language. The candidate can still switch it, and the chat then follows whatever
// language they write in.
export const dynamic = 'force-dynamic'

export default async function Home({ searchParams }: { searchParams: Promise<{ lang?: string }> }) {
  const { lang } = await searchParams
  const accept = (await headers()).get('accept-language') ?? ''
  const initial: Lang = lang === 'en' || lang === 'es' ? lang : accept.toLowerCase().startsWith('en') ? 'en' : 'es'
  return <Start initialLang={initial} />
}
