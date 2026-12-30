/** Доля высоты графика сверху до нулевой линии: выше нуля — прибыль, ниже — убыток. */
export function zeroSplitOffset(values: number[]): number {
  if (!values.length) return 1
  const max = Math.max(0, ...values)
  const min = Math.min(0, ...values)
  if (max === min) return max >= 0 ? 1 : 0
  return max / (max - min)
}
