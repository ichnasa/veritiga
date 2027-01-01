const idNumber = new Intl.NumberFormat("id-ID")

/** Formats an IDR amount with Indonesian thousand separators: `Rp 3.000.000`. */
export function formatIDR(value: number): string {
  return value < 0 ? `-Rp ${idNumber.format(-value)}` : `Rp ${idNumber.format(value)}`
}

/** Formats an ISO timestamp for display, e.g. `2 Jan 2027, 10.05.31`. */
export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString("id-ID", {
    dateStyle: "medium",
    timeStyle: "medium",
  })
}
