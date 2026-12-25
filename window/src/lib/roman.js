// Roman numerals, for floors, steps, and the year in the colophon.
const NUMERALS = [
  [1000, "M"], [900, "CM"], [500, "D"], [400, "CD"], [100, "C"], [90, "XC"],
  [50, "L"], [40, "XL"], [10, "X"], [9, "IX"], [5, "V"], [4, "IV"], [1, "I"],
];

export function roman(value) {
  let left = Math.floor(Number(value));
  if (!(left > 0 && left < 4000)) return String(value);
  let out = "";
  for (const [size, letters] of NUMERALS) {
    while (left >= size) {
      out += letters;
      left -= size;
    }
  }
  return out;
}
