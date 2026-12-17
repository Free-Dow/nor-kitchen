// Strict ingredient-row parser: amount, unit and food must all match, in that order.
const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
export function parseRow(txt, unit, food) {
  const re = new RegExp(`^([0-9]+(?:[.,][0-9]+)?)\\s*${esc(unit)}\\s+${esc(food)}\\b`, 'i');
  const m = txt.replace(/\s+/g, ' ').trim().match(re);
  return m ? parseFloat(m[1].replace(',', '.')) : NaN;
}
