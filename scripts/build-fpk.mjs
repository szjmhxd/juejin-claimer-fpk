#!/usr/bin/env node
/**
 * 零依赖 .fpk 打包器（飞牛 fnOS，juejin-claimer 专用；结构沿用 epic-claimer-fpk 的打包脚本）。
 *
 * fpk 本质是 tar.gz：
 *   manifest      key=value 清单（含 app.tgz 的 md5）
 *   app.tgz       应用文件（解压到 TRIM_APPDEST，即 /var/apps/<app>/target）；
 *                 桌面入口必须是 app.tgz 里的 ui/config（target/ui/config），manifest 的
 *                 desktop_uidir=ui 才能被 fnOS 识别并显示「打开」按钮与桌面图标；
 *                 同时带上 config/（privilege / resource）
 *   cmd/          生命周期脚本 main / install_* / upgrade_* / uninstall_*
 *   config/       privilege（run-as: root）/ resource
 *   wizard/       安装、卸载向导
 *   ICON.PNG / ICON_256.PNG
 *
 * 用法：
 *   node scripts/build-fpk.mjs
 *   node scripts/build-fpk.mjs --version 1.0.1
 */
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import crypto from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const FPK_DIR = path.join(ROOT, 'fpk');
const APP_SRC_DIR = path.join(ROOT, 'vendor', 'app');
const DIST = path.join(ROOT, 'dist');
const APPNAME_FALLBACK = 'juejin-claimer';
const args = process.argv.slice(2);
function arg(name, fallback) {
  const i = args.indexOf(`--${name}`);
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback;
}

/* ---------- 极简 tar 写入（ustar），Windows 也可构建 ---------- */
function octal(value, width) {
  return Math.max(0, Math.floor(value)).toString(8).padStart(width - 1, '0') + '\0';
}
function tarHeader(name, size, mode, type, mtime) {
  const buf = Buffer.alloc(512, 0);
  let nm = name;
  let prefix = '';
  if (Buffer.byteLength(nm) > 100) {
    const parts = nm.split('/');
    prefix = parts.shift();
    nm = parts.join('/');
    while (Buffer.byteLength(prefix) > 155 && parts.length > 1) {
      prefix = prefix.split('/').slice(1).join('/');
    }
  }
  buf.write(nm, 0, 100, 'utf8');
  buf.write(octal(mode & 0o7777, 7), 100, 8, 'ascii');
  buf.write(octal(0, 7), 108, 8, 'ascii');
  buf.write(octal(0, 7), 116, 8, 'ascii');
  buf.write(octal(size, 11), 124, 12, 'ascii');
  buf.write(octal(mtime, 11), 136, 12, 'ascii');
  buf.fill(' ', 148, 156);
  buf.write(type, 156, 1, 'ascii');
  buf.write('ustar\0', 257, 6, 'ascii');
  buf.write('00', 263, 2, 'ascii');
  buf.write('root', 265, 32, 'ascii');
  buf.write('root', 297, 32, 'ascii');
  buf.write(octal(0, 7), 329, 8, 'ascii');
  buf.write(octal(0, 7), 337, 8, 'ascii');
  buf.write(prefix, 345, 155, 'utf8');
  let sum = 0;
  for (const b of buf) sum += b;
  buf.write(sum.toString(8).padStart(6, '0') + '\0 ', 148, 8, 'ascii');
  return buf;
}
function walkTar(dir, base = '') {
  const entries = [];
  const items = fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name));
  for (const item of items) {
    if (item.name === '__pycache__' || item.name.endsWith('.pyc')) continue;
    const rel = base ? `${base}/${item.name}` : item.name;
    const full = path.join(dir, item.name);
    if (item.isDirectory()) {
      entries.push({ name: `${rel}/`, type: '5', mode: 0o755, size: 0, full });
      entries.push(...walkTar(full, rel));
    } else if (item.isFile()) {
      const isExec = rel.startsWith('cmd/') || /\.sh$/.test(item.name) || rel.startsWith('bin/') || item.name.endsWith('.py');
      entries.push({ name: rel, type: '0', mode: isExec ? 0o755 : 0o644, size: fs.statSync(full).size, full });
    }
  }
  return entries;
}
function tarBuffer(dir) {
  const chunks = [];
  const mtime = Math.floor(Date.now() / 1000);
  for (const entry of walkTar(dir)) {
    chunks.push(tarHeader(entry.name, entry.size, entry.mode, entry.type, mtime));
    if (entry.type === '0') {
      const data = fs.readFileSync(entry.full);
      chunks.push(data);
      const pad = (512 - (data.length % 512)) % 512;
      if (pad) chunks.push(Buffer.alloc(pad, 0));
    }
  }
  chunks.push(Buffer.alloc(1024, 0));
  return Buffer.concat(chunks);
}
function tarGz(dir) {
  return zlib.gzipSync(tarBuffer(dir), { level: 9 });
}

/* ---------- 校验 ---------- */
function assertFile(file) {
  if (!fs.existsSync(file)) {
    console.error(`[build-fpk] 缺少必需文件：${path.relative(ROOT, file)}`);
    process.exit(1);
  }
}
function copyDir(src, dest) {
  fs.mkdirSync(dest, { recursive: true });
  for (const item of fs.readdirSync(src, { withFileTypes: true })) {
    const s = path.join(src, item.name);
    const d = path.join(dest, item.name);
    if (item.isDirectory()) copyDir(s, d);
    else if (item.isFile()) fs.copyFileSync(s, d);
  }
}
function assertLfScripts() {
  const bad = [];
  const checkFile = (file) => {
    if (fs.readFileSync(file).includes(Buffer.from('\r\n'))) bad.push(path.relative(ROOT, file));
  };
  const walk = (dir, exts) => {
    if (!fs.existsSync(dir)) return;
    for (const item of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, item.name);
      if (item.isDirectory()) {
        if (item.name === '__pycache__' || item.name === 'images') continue;
        walk(full, exts);
      } else if (item.isFile() && exts.some((e) => item.name.endsWith(e))) {
        checkFile(full);
      }
    }
  };
  walk(path.join(FPK_DIR, 'cmd'), ['']);
  walk(path.join(FPK_DIR, 'wizard'), ['']);
  walk(APP_SRC_DIR, ['.py', '.js', '.css', '.html', '.svg', '.json', 'config']);
  if (bad.length) {
    console.error('[build-fpk] 以下文件包含 CRLF 换行，请改为 LF 后再打包：');
    for (const file of bad) console.error(`  - ${file}`);
    process.exit(1);
  }
}
function findPython() {
  const cands = [process.env.PYTHON, 'python', 'python3'].filter(Boolean);
  for (const cmd of cands) {
    const r = spawnSync(cmd, ['--version'], { encoding: 'utf8' });
    if (r.status === 0) return cmd;
  }
  return '';
}
function assertSyntax() {
  const js = path.join(APP_SRC_DIR, 'ui', 'app.js');
  assertFile(js);
  const nodeCheck = spawnSync(process.execPath, ['--check', js], { encoding: 'utf8' });
  if (nodeCheck.status !== 0) {
    console.error('[build-fpk] app.js 语法检查失败：\n' + (nodeCheck.stderr || nodeCheck.stdout));
    process.exit(1);
  }
  const py = findPython();
  if (!py) {
    console.warn('[build-fpk] 未找到 python / python3，跳过 Python 语法检查（打包继续）');
  } else {
    for (const name of ['juejin-claimer.py', 'juejin_claimer_web.py']) {
      const target = path.join(APP_SRC_DIR, name);
      assertFile(target);
      const code = 'import sys; src=open(sys.argv[1],encoding="utf-8").read(); compile(src, sys.argv[1], "exec")';
      const r = spawnSync(py, ['-c', code, target], { encoding: 'utf8' });
      if (r.status !== 0) {
        console.error(`[build-fpk] ${name} 语法检查失败：\n` + (r.stderr || r.stdout));
        process.exit(1);
      }
    }
  }
  for (const jsonFile of [
    path.join(FPK_DIR, 'ui', 'config'),
    path.join(FPK_DIR, 'wizard', 'install'),
    path.join(FPK_DIR, 'wizard', 'uninstall'),
    path.join(FPK_DIR, 'config', 'privilege'),
    path.join(FPK_DIR, 'config', 'resource'),
  ]) {
    assertFile(jsonFile);
    try {
      JSON.parse(fs.readFileSync(jsonFile, 'utf8'));
    } catch (err) {
      console.error(`[build-fpk] JSON 无效：${path.relative(ROOT, jsonFile)}：${err.message}`);
      process.exit(1);
    }
  }
  console.log('[build-fpk] 语法与 JSON 校验通过');
}

/* ---------- 构建 ---------- */
function buildOne(platform, version) {
  const stage = path.join(DIST, 'stage', platform);
  fs.rmSync(stage, { recursive: true, force: true });
  fs.mkdirSync(stage, { recursive: true });
  const appDir = path.join(stage, 'app');
  fs.mkdirSync(appDir, { recursive: true });
  assertFile(path.join(APP_SRC_DIR, `${APPNAME_FALLBACK}.py`));
  copyDir(APP_SRC_DIR, appDir);
  // 桌面入口配置与图标：必须解压到 target/ui（fnOS 按 manifest 的 desktop_uidir=ui 在 TRIM_APPDEST 下找 ui/config），
  // 放在 fpk 外层包根目录不会被识别，应用中心只会显示「停用」而没有「打开」按钮和桌面图标。
  assertFile(path.join(FPK_DIR, 'ui', 'config'));
  copyDir(path.join(FPK_DIR, 'ui'), path.join(appDir, 'ui'));
  // 与 fnpack 产物保持一致：privilege / resource 也放一份进 app.tgz
  copyDir(path.join(FPK_DIR, 'config'), path.join(appDir, 'config'));
  const appTgz = tarGz(appDir);
  const checksum = crypto.createHash('md5').update(appTgz).digest('hex');
  const pkgDir = path.join(stage, 'package');
  fs.mkdirSync(pkgDir, { recursive: true });
  fs.writeFileSync(path.join(pkgDir, 'app.tgz'), appTgz);
  for (const dir of ['cmd', 'config', 'wizard']) {
    const src = path.join(FPK_DIR, dir);
    assertFile(src);
    copyDir(src, path.join(pkgDir, dir));
  }
  for (const icon of ['ICON.PNG', 'ICON_256.PNG']) {
    assertFile(path.join(FPK_DIR, icon));
    fs.copyFileSync(path.join(FPK_DIR, icon), path.join(pkgDir, icon));
  }
  let manifest = fs.readFileSync(path.join(FPK_DIR, 'manifest'), 'utf8');
  if (!manifest.endsWith('\n')) manifest += '\n';
  manifest = manifest.replace(/^version\s*=.*$/m, `version = ${version}`);
  manifest = manifest.replace(/^platform\s*=.*$/m, `platform = ${platform}`);
  if (/^checksum\s*=.*$/m.test(manifest)) {
    manifest = manifest.replace(/^checksum\s*=.*$/m, `checksum = ${checksum}`);
  } else {
    manifest += `checksum = ${checksum}\n`;
  }
  manifest = manifest.replace(/\n{2,}$/, '\n');
  fs.writeFileSync(path.join(pkgDir, 'manifest'), manifest);
  const appname = (manifest.match(/^appname\s*=\s*(.+)$/m) || [, APPNAME_FALLBACK])[1].trim();
  const fpkName = `${appname}_${version}_${platform}.fpk`;
  const outFile = path.join(DIST, fpkName);
  const outerGz = tarGz(pkgDir);
  const sha256 = crypto.createHash('sha256').update(outerGz).digest('hex');
  fs.writeFileSync(outFile, outerGz);
  const size = fs.statSync(outFile).size;
  console.log(`[build-fpk] ${fpkName}  ${(size / 1024).toFixed(1)} KB`);
  console.log(`[build-fpk]   app.tgz md5 = ${checksum}`);
  console.log(`[build-fpk]   fpk sha256 = ${sha256}`);
  console.log(`[build-fpk]   平台=${platform}  版本=${version}`);
  return { outFile, name: fpkName, sha256 };
}
function main() {
  fs.mkdirSync(DIST, { recursive: true });
  assertLfScripts();
  assertSyntax();
  const platformArg = arg('platform', 'all');
  if (!['all', 'arm', 'x86'].includes(platformArg)) {
    console.error('[build-fpk] --platform 只能是 all / arm / x86');
    process.exit(1);
  }
  const manifestText = fs.readFileSync(path.join(FPK_DIR, 'manifest'), 'utf8');
  const version = arg('version', (manifestText.match(/^version\s*=\s*(.+)$/m) || [, '1.0.0'])[1].trim());
  const out = buildOne(platformArg, version);
  fs.writeFileSync(path.join(DIST, 'SHA256SUMS.txt'), `${out.sha256}  ${out.name}\n`, 'ascii');
  console.log('');
  console.log('安装包：' + path.relative(process.cwd(), out.outFile));
  console.log('安装：fnOS 应用中心 → 手动安装 → 选择 .fpk 文件');
}
main();