// Pure geometry for the Observed data chart (M06): dates on x, transit calls on y. Shares the
// plot area, scaling and path helpers of the price chart, with a count domain instead of 0..1.
import { type Domain, type Point } from './chart'

const DAY = 86400

export const dayNumber = (iso: string): number => Date.parse(`${iso}T00:00:00Z`) / 1000 / DAY

export function countDomain(series: Point[][], levels: number[], t0: number, t1: number): Domain | null {
  const values = [...series.flat().map(p => p.p), ...levels]
  if (!values.length) return null
  const top = Math.max(...values)
  return {t0, t1: t1 > t0 ? t1 : t0 + 1, p0: 0, p1: top > 0 ? top * 1.1 : 1}
}

export const points = (rows: {date: string; value: number | null}[]): Point[] =>
  rows.filter(r => r.value !== null).map(r => ({t: dayNumber(r.date), p: r.value as number}))
