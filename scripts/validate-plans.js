#!/usr/bin/env node
'use strict';
// plans/plans.json doğrulaması: şema, mantık (üst paket alt paketten az olamaz), fiyatın koda gömülmediği.
const fs = require('fs');
const p = JSON.parse(fs.readFileSync('plans/plans.json', 'utf8'));
const errs = [];
if (!p.project) errs.push('project yok');
if (!Array.isArray(p.plans) || p.plans.length < 2) errs.push('en az 2 paket gerekli');
const ids = new Set();
for (const pl of p.plans || []) {
  if (!pl.id || ids.has(pl.id)) errs.push('paket id eksik/yinelenen: ' + pl.id); ids.add(pl.id);
  if (!pl.limits || typeof pl.limits !== 'object') errs.push(pl.id + ': limits yok');
  if (!Array.isArray(pl.highlights) || !pl.highlights.length) errs.push(pl.id + ': highlights (kullanıcıya gösterilen özellikler) yok');
  if (!pl.price_label) errs.push(pl.id + ': price_label yok (fiyat belli değilse "Fiyat yakında")');
  if (pl.id !== 'free' && pl.id !== 'member') { if (!Number.isInteger(pl.price_try) || pl.price_try <= 0) errs.push(pl.id + ': price_try (aylık TL, tam sayı) gerekli'); else if (!String(pl.price_label).includes('₺' + pl.price_try)) errs.push(pl.id + ': price_label tutarla uyuşmuyor (' + pl.price_label + ' / ₺' + pl.price_try + ')'); }
  if (pl.price !== null && pl.price !== undefined && pl.id !== 'free') errs.push(pl.id + ': fiyat koda yazılmaz; sağlayıcıda (Stripe/iyzico) tanımlanır, price=null olmalı');
}
const order = (p.plans || []).map(x => x.limits || {});
for (let i = 1; i < order.length; i++) for (const k of Object.keys(order[i - 1])) {
  if (/Min/.test(k)) continue; // en kısa aralık gibi alanlarda küçük değer daha iyidir
  const a = order[i - 1][k], b = order[i][k];
  if (typeof a === 'number' && typeof b === 'number' && a !== -1 && (b !== -1 && b < a)) errs.push(`${p.plans[i].id}.${k} (${b}) alt paketten (${a}) düşük`);
}
if (errs.length) { console.error(errs.join('\n')); process.exit(1); }
console.log('Paket tanımı geçerli: ' + p.plans.map(x => x.id).join(' < '));
