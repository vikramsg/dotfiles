// The local date and time as the bar shows them, and when the shown minute ends. English names
// from fixed lists, not Intl, so the text doesn't depend on the runtime's locale data.

// "Wed 16 Dec · 11:53", in local time.
export function formatDateTime(date) {
  const days = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const pad = (n) => String(n).padStart(2, "0");
  return `${days[date.getDay()]} ${date.getDate()} ${months[date.getMonth()]} · ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

// Milliseconds from `date` to the start of the next minute: 1 to 60000.
export function msUntilNextMinute(date) {
  return 60000 - (date.getSeconds() * 1000 + date.getMilliseconds());
}
