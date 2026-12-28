import { describe, expect, it } from 'vitest';

import { generateApiToken, sha256Hex } from './token-crypto';

describe('token crypto helpers', () => {
  it('generates a 64-char lowercase hex token', () => {
    const first = generateApiToken();
    const second = generateApiToken();
    expect(first).toMatch(/^[0-9a-f]{64}$/);
    expect(second).toMatch(/^[0-9a-f]{64}$/);
    expect(first).not.toBe(second);
  });

  it('hashes abc with SHA-256', async () => {
    await expect(sha256Hex('abc')).resolves.toBe(
      'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad',
    );
  });

  it('hashes UTF-8 text with SHA-256', async () => {
    await expect(sha256Hex('привет')).resolves.toBe(
      'e58f1e8c55fa105bdd3f40e5037eb0b039b5998d52c05e6cd98878dd2da5cab2',
    );
  });

  it('hashes generated tokens deterministically', async () => {
    const token = generateApiToken();
    const first = await sha256Hex(token);
    const second = await sha256Hex(token);
    expect(first).toMatch(/^[0-9a-f]{64}$/);
    expect(second).toBe(first);
  });
});
