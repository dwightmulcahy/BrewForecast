// Only offset-aware instants are converted. Calendar dates are not instants.
const formatter = new Intl.DateTimeFormat('en-US', {
  month:'short', day:'numeric', year:'numeric',
  hour:'numeric', minute:'2-digit', second:'2-digit', hour12:true
});
export function formatTimestamp(value) {
  if (value == null || value === '') return 'Unavailable';
  if (typeof value !== 'string' || !/T.*(?:Z|[+-]\d{2}:\d{2})$/i.test(value)) return String(value);
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Unavailable' : formatter.format(date);
}
