/**
 * Setting an optional property only when its value is defined. With `exactOptionalPropertyTypes`
 * (TS-03), an optional property may be absent but never `undefined`. `design-system` cannot import
 * a feature (TS-06), so it writes the same check inline.
 */

/**
 * Build an object that has the property when the value is defined, and is empty otherwise. Spread
 * it into an object literal or into JSX props.
 */
export function optionalField<Key extends string, Value>(
  key: Key,
  value: Value | undefined,
): Partial<Record<Key, Value>> {
  const field: Partial<Record<Key, Value>> = {};
  if (value !== undefined) {
    field[key] = value;
  }
  return field;
}
