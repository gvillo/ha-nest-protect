// Solve one Google iOSGuard challenge for the Nest Protect Google Home sign-in.
// Reads JSON from stdin: {setup, challenge, deviceId, bundleId}
// Writes JSON to stdout: {ok:true, result} or {ok:false, code}
//
// The challenge runtime is vendored from nest-google-home-signin (Apache-2.0).

import fs from 'node:fs';
import { loadObjCCatalog } from './src/metadata.mjs';
import { runChallengeIsolated } from './src/worker.mjs';

const chunks = [];
for await (const chunk of process.stdin) {
  chunks.push(chunk);
}

const fail = (code) => {
  process.stdout.write(JSON.stringify({ ok: false, code }));
  process.exitCode = 1;
};

try {
  const input = JSON.parse(Buffer.concat(chunks).toString('utf8'));
  if (
    typeof input?.setup !== 'string' ||
    typeof input?.challenge !== 'string' ||
    typeof input?.deviceId !== 'string' ||
    typeof input?.bundleId !== 'string'
  ) {
    fail('INPUT_INVALID');
  } else {
    const catalog = loadObjCCatalog();
    const model = JSON.parse(
      fs.readFileSync(new URL('./data/app-context.json', import.meta.url), 'utf8'),
    );
    const result = await runChallengeIsolated({
      setup: input.setup,
      challenge: input.challenge,
      model,
      catalog,
      deviceId: input.deviceId,
      bundleId: input.bundleId,
    });
    process.stdout.write(JSON.stringify({ ok: true, result }));
  }
} catch (err) {
  fail(typeof err?.code === 'string' ? err.code : 'CHALLENGE_FAILED');
}
