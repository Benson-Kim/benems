export const countText = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

export const counted = (n: number, one: string, many: string) => (n === 0 ? [] : [countText(n, one, many)])
