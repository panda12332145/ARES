#!/usr/bin/env node
/*
 * ARES wrapper for the Cloudflare security-audit validators on Windows.
 *
 * The upstream CLIs (validate-findings.cjs / validate-coverage-ledger.cjs) refuse to run when the OS has no
 * O_NOFOLLOW/O_NONBLOCK, which is always the case on Windows. This wrapper keeps the upstream validation logic
 * unchanged (it imports the exported validateDocument / preflightJsonText) and replaces only the file read with a
 * Windows-safe equivalent: reject symlinks/reparse points and non-regular files, enforce the upstream byte limit
 * before and while reading, verify that the opened file is the same one that was checked, decode strict UTF-8.
 * On POSIX it simply delegates to the upstream CLI.
 *
 * Usage: node .claude/scripts/security-audit-validate.cjs findings <findings.json>
 *        node .claude/scripts/security-audit-validate.cjs ledger   <coverage-ledger.json>
 */
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const { spawnSync } = require("node:child_process");

const SKILL = path.resolve(__dirname, "..", "skills", "security-audit");
const findingsMod = require(path.join(SKILL, "validate-findings.cjs"));
const ledgerMod = require(path.join(SKILL, "validate-coverage-ledger.cjs"));
const MAX = Math.min(findingsMod.LIMITS.inputBytes, ledgerMod.LIMITS.inputBytes);
const UTF8 = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });

function safeRead(file) {
  const before = fs.lstatSync(file, { bigint: true });
  if (before.isSymbolicLink()) throw new Error("input must not be a symlink");
  if (!before.isFile()) throw new Error("input must be a regular file");
  if (before.size > BigInt(MAX)) throw new Error(`input exceeds ${MAX} byte limit`);
  const fd = fs.openSync(file, fs.constants.O_RDONLY);
  try {
    const st = fs.fstatSync(fd, { bigint: true });
    if (!st.isFile() || st.ino !== before.ino || st.dev !== before.dev || st.size !== before.size) {
      throw new Error("input changed between check and open");
    }
    const chunks = [];
    const buf = Buffer.alloc(64 * 1024);
    let total = 0;
    for (;;) {
      const n = fs.readSync(fd, buf, 0, buf.length, null);
      if (n === 0) break;
      total += n;
      if (total > MAX) throw new Error(`input exceeds ${MAX} byte limit`);
      chunks.push(Buffer.from(buf.subarray(0, n)));
    }
    if (BigInt(total) !== st.size) throw new Error("input changed while reading");
    return UTF8.decode(Buffer.concat(chunks, total));
  } finally {
    fs.closeSync(fd);
  }
}

function main(kind, file) {
  if (!["findings", "ledger"].includes(kind) || !file) {
    console.error("Usage: node security-audit-validate.cjs <findings|ledger> <file.json>");
    return 1;
  }
  const upstream = kind === "findings" ? "validate-findings.cjs" : "validate-coverage-ledger.cjs";
  const nofollow = fs.constants.O_NOFOLLOW;
  if (Number.isInteger(nofollow) && nofollow !== 0) {
    const r = spawnSync(process.execPath, [path.join(SKILL, upstream), file], { stdio: "inherit" });
    return r.status ?? 1;
  }
  let doc;
  try {
    const text = safeRead(file);
    ledgerMod.preflightJsonText(text); // upstream structural limits (depth, value count)
    doc = JSON.parse(text);
  } catch (e) {
    console.error(`Failed to read ${kind} JSON: ${e.message}`);
    return 1;
  }
  let errors;
  if (kind === "findings") {
    const schema = JSON.parse(fs.readFileSync(path.join(SKILL, "report-schema.json"), "utf8"));
    const schemaErrors = findingsMod.collectSchemaErrors(schema);
    if (schemaErrors.length) {
      console.error("Failed to load report-schema.json");
      return 1;
    }
    errors = findingsMod.validateDocument(doc, schema);
  } else {
    errors = ledgerMod.validateDocument(doc);
  }
  for (const m of errors) console.error("ERROR:", String(m).replace(/[\u0000-\u001f\u007f-\u009f]/g, "?"));
  if (errors.length) {
    console.error(`FAIL: ${errors.length} validation error(s)`);
    return 1;
  }
  console.log(`PASS: ${Array.isArray(doc) ? doc.length : 0} ${kind === "findings" ? "findings" : "coverage units"} valid (windows-safe read)`);
  return 0;
}

process.exit(main(process.argv[2], process.argv[3]));
