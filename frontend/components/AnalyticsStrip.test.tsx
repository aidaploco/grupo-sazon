import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { duration, percent, stageLabel } from '@/lib/format'
import { parseAnalytics } from '@/lib/parse'
import AnalyticsStrip from './AnalyticsStrip'

// The same numbers the backend test counts by hand.
const week = parseAnalytics({
  started: 13,
  completed: 5,
  completion_rate: 5 / 13,
  by_state: { qualified: 2, disqualified: 2, needs_review: 1, abandoned: 6, stalled: 1, in_progress: 1 },
  duration: { count: 5, average_s: 96, median_s: 90 },
  drop_off: [
    { stage: 'consent', abandoned: 2, quiet: 0 },
    { stage: 'licence', abandoned: 2, quiet: 0 },
    { stage: 'experience_years', abandoned: 0, quiet: 1 },
  ],
  disqualified: [
    { reason: 'no_licence', count: 1 },
    { reason: 'out_of_area', count: 1 },
  ],
})

describe('AnalyticsStrip', () => {
  it('shows counts beside the rates, the average with its median, and where applicants stop', () => {
    render(<AnalyticsStrip data={week} />)
    expect(screen.getByText('5 of 13')).toBeInTheDocument()
    expect(screen.getByText('38% reached a result')).toBeInTheDocument()
    expect(screen.getByText('1 min 36 s')).toBeInTheDocument()
    expect(screen.getByText('median 1 min 30 s')).toBeInTheDocument()
    expect(screen.getByText('1 quiet now')).toBeInTheDocument()
    expect(screen.getAllByText('2 left')).toHaveLength(2)
    expect(screen.getByText('no licence')).toBeInTheDocument()
    expect(screen.getByText('2 still open or quiet')).toBeInTheDocument() // 13 started - 5 finished - 6 who left
  })

  it('says so when nothing started, instead of showing a rate', () => {
    render(<AnalyticsStrip data={parseAnalytics({ started: 0, completed: 0, completion_rate: null })} />)
    expect(screen.getByText(/No conversations started/)).toBeInTheDocument()
    expect(screen.queryByText(/reached a result/)).toBeNull()
  })

  it('shows a dash, not 0, when there is no rate or duration to show', () => {
    expect(percent(null)).toBe('—')
    expect(duration(null)).toBe('—')
    render(
      <AnalyticsStrip
        data={parseAnalytics({ started: 2, completed: 0, completion_rate: 0, duration: { count: 0, average_s: null, median_s: null } })}
      />,
    )
    expect(screen.getByText('0 of 2')).toBeInTheDocument()
    expect(screen.getByText('no finished conversation')).toBeInTheDocument()
  })

  it('renders nothing until the numbers have loaded', () => {
    const { container } = render(<AnalyticsStrip data={null} />)
    expect(container).toBeEmptyDOMElement()
  })
})

describe('formatting', () => {
  it('writes durations a person can read', () => {
    expect(duration(45)).toBe('45 s')
    expect(duration(107)).toBe('1 min 47 s')
    expect(duration(7500)).toBe('2 h 5 min')
    expect(percent(0.6)).toBe('60%')
  })
  it('names the stages, and survives one it does not know', () => {
    expect(stageLabel('licence')).toBe("Driver's licence")
    expect(stageLabel('new_stage')).toBe('new stage')
  })
})

describe('parseAnalytics', () => {
  it('turns anything malformed into safe defaults', () => {
    const a = parseAnalytics({ started: 'x', drop_off: [null, 5], disqualified: 'no', duration: 7 })
    expect(a.started).toBe(0)
    expect(a.completionRate).toBeNull()
    expect(a.duration).toEqual({ count: 0, averageS: null, medianS: null })
    expect(a.disqualified).toEqual([])
    expect(a.dropOff).toHaveLength(2)
  })
})
