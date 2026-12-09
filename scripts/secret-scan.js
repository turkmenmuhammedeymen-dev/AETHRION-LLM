#!/usr/bin/env node
'use strict';
// Gizli anahtar taraması: izlenen dosyalarda bilinen sır biçimlerini arar. Bulursa çıkış kodu 1.
const { execFileSync } = require('child_process');
const fs = require('fs');
const PATTERNS = [
  ['Stripe canlı anahtar', /\b(sk|rk)_live_[0-9A-Za-z]{16,}/],
  ['Stripe webhook sırrı', /\bwhsec_[0-9A-Za-z]{16,}/],
  ['GitHub token', /\b(ghp|gho|ghs|ghu)_[0-9A-Za-z]{30,}|\bgithub_pat_[0-9A-Za-z_]{40,}/],
  ['HuggingFace token', /\bhf_[0-9A-Za-z]{34,}/],
  ['Google API anahtarı', /\bAIza[0-9A-Za-z_-]{35}\b/],
  ['AWS erişim anahtarı', /\bAKIA[0-9A-Z]{16}\b/],
  ['Özel anahtar', /-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----/],
  ['Slack token', /\bxox[baprs]-[0-9A-Za-z-]{20,}/]
];
const files = execFileSync('git', ['ls-files', '-z'], { maxBuffer: 1 << 28 }).toString().split('\0').filter(Boolean);
let bad = 0;
for (const f of files) {
  if (/\.(png|jpe?g|gif|webp|ico|woff2?|ttf|pdf|zip|gz|mp3|wav|mp4|bin|pt|safetensors|npy|npz)$/i.test(f)) continue;
  let t; try { const st = fs.statSync(f); if (!st.isFile() || st.size > 5e6) continue; t = fs.readFileSync(f, 'utf8'); } catch (e) { continue; }
  for (const [name, re] of PATTERNS) { const m = re.exec(t); if (m) { bad++; console.error(`SIR BULUNDU: ${name} -> ${f} (${m[0].slice(0, 8)}…)`); } }
}
if (bad) { console.error(`\n${bad} olası sır bulundu. Anahtarı iptal et ve depodan kaldır.`); process.exit(1); }
console.log(`Gizli anahtar taraması temiz (${files.length} dosya).`);
