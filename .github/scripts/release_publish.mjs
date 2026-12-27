// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0

import { Buffer } from 'node:buffer';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import * as fs from 'node:fs';
import path from 'node:path';

const help = {
  description: 'Replace releases through verified drafts, attach current reports, and publish.',
  author: 'Gill-Bates',
  link: 'https://github.com/Gill-Bates/fetchly/blob/main/.github/workflows/docker-build.yml'
};

/** Called by actions/github-script with its github, context, core objects and workflow environment. */
export default async function publishRelease({ github, context, core, env }) {
  const python = env.PYTHON || 'python3';
  const helper = import.meta.dirname;
  const shared = (code, values) => execFileSync(python,
    ['-c', 'import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); from ci_output import log, print_header; ' + code,
      helper, ...values], {encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit']});
  shared('print_header(Path(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5])',
    [import.meta.filename, help.description, help.author, help.link]);
  const info = text => shared('log("info", sys.argv[2])', [text]);
  const error = text => shared('log("error", sys.argv[2])', [text]);
  const versionPattern = execFileSync(python,
    ['-c', 'import sys; sys.path.insert(0, sys.argv[1]); from release_version import VERSION_PATTERN; sys.stdout.write(VERSION_PATTERN)', helper],
    {encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit']});

  const version = env.VERSION;
  const imageName = env.IMAGE_NAME;
  if (typeof version !== 'string' || version !== version.trim() ||
      !new RegExp(versionPattern).test(version)) {
    throw new Error('VERSION must be a release version.');
  }
  if (typeof imageName !== 'string' || imageName !== imageName.trim() ||
      !/^[a-z0-9]+(?:[._-][a-z0-9]+)*\/[a-z0-9]+(?:[._-][a-z0-9]+)*$/.test(imageName)) {
    throw new Error('IMAGE_NAME must be a Docker Hub namespace/repository.');
  }
  if (!['true', 'false'].includes(env.LATEST_PUBLISHED)) {
    throw new Error('LATEST_PUBLISHED must be true or false.');
  }
  const rollback = env.ROLLBACK_REFERENCE;
  if (rollback !== 'none' &&
      (typeof rollback !== 'string' || !rollback.startsWith(imageName + '@sha256:') ||
       !/^[a-z0-9/._-]+@sha256:[0-9a-f]{64}$/.test(rollback))) {
    throw new Error('ROLLBACK_REFERENCE must be the verified previous index or none.');
  }
  const arches = fs.readdirSync('digests').sort();
  if (!arches.length || arches.some(arch => arch !== arch.trim() || !/^[a-z0-9]+(?:[._-][a-z0-9]+)*$/.test(arch))) {
    throw new Error('Digest files must name at least one valid architecture.');
  }
  const isPrerelease = version.includes('-');
  const latestPublished = env.LATEST_PUBLISHED === 'true';
  const tagName = 'v' + version;
  const platformNote = arches.length > 1
    ? 'multi-arch: ' + arches.map(a => 'linux/' + a).join(', ')
    : 'linux/' + arches[0];

  // A missing verdict from trivy_report.py is never rendered as clean.
  function parseTrivyStatus(arch) {
    const file = path.join('trivy-reports', `trivy-findings-${arch}`, `trivy-${arch}.status`);
    try {
      return fs.readFileSync(file, 'utf8').trim() || '❓ UNKNOWN: empty verdict';
    } catch {
      return '❓ UNKNOWN: no verdict recorded';
    }
  }
  function extractVersionSection(markdown, targetVersion) {
    const headingPattern = /^## \[([^\]]+)\] - .+$/gm;
    let startIndex = -1;
    let endIndex = markdown.length;
    let match;
    while ((match = headingPattern.exec(markdown)) !== null) {
      if (startIndex === -1 && match[1] === targetVersion) {
        startIndex = match.index;
        continue;
      }
      if (startIndex !== -1) {
        endIndex = match.index;
        break;
      }
    }
    if (startIndex === -1) return null;
    // Older entries are folded in details blocks; their opening marker ends the release section.
    const detailsIndex = markdown.indexOf('<details', startIndex);
    if (detailsIndex !== -1 && detailsIndex < endIndex) endIndex = detailsIndex;
    return markdown.slice(startIndex, endIndex).trim();
  }

  let changelogSection = null;
  try {
    const changelogText = fs.readFileSync('CHANGELOG.md', 'utf8');
    changelogSection = extractVersionSection(changelogText, version);
    if (!changelogSection) info('No matching changelog section found for version ' + version);
  } catch (err) {
    info('Could not read CHANGELOG.md: ' + err.message);
  }

  const tags = ['- `' + imageName + ':' + version + '` (' + platformNote + ')'];
  if (isPrerelease) {
    tags.push('- `latest` unchanged: prereleases do not move it.');
  } else if (!latestPublished) {
    tags.push('- `latest` unchanged: a newer version is already published.');
  } else {
    tags.push('- `' + imageName + ':latest` (' + platformNote + ')');
  }
  const runUrl = `https://github.com/${context.repo.owner}/${context.repo.repo}/actions/runs/${context.runId}`;
  // Reports are attached to the release; run artifacts expire.
  const assetBase = `https://github.com/${context.repo.owner}/${context.repo.repo}/releases/download/${tagName}`;
  const scanRows = arches.map(arch =>
    '| ' + arch + ' | ' + parseTrivyStatus(arch) +
    ' | [trivy-' + arch + '.json](' + assetBase + '/trivy-' + arch + '.json) |'
  );
  const body = [
    '### Available Tags', ...tags, '', '### Security Scan Results', '',
    '| Architecture | Status | Findings |', '|---|---|---|', ...scanRows,
    '| run | workflow details | [Actions Run](' + runUrl + ') |', '',
    '> Complete [Trivy](https://trivy.dev/) report per architecture. Fixable HIGH/CRITICAL vulnerabilities without an unexpired `.trivyignore` entry block the release; unfixed ones are counted only.',
    '', '### Rollback', rollback === 'none' ? 'No previous stable release is available.' :
      'Previous release index (including its platform images): `' + rollback + '`\n\n```sh\ndocker pull ' + rollback + '\n```',
    '', '### Changelog', changelogSection || '_No matching CHANGELOG entry found for this version._', '',
    '<!-- fetchly-release-owner:' + JSON.stringify({owner: context.repo.owner, repo: context.repo.repo,
      image: imageName, version, run: String(context.runId)}) + ' -->'
  ].join('\n');

  const owner = context.repo.owner;
  const repo = context.repo.repo;
  const makeLatest = !isPrerelease && latestPublished ? 'true' : 'false';
  // A separate staging tag avoids GitHub's release-tag uniqueness constraint.
  const stagedTag = 'fetchly-release-staging-' + tagName;
  const ownsDraft = release => {
    const match = /\n<!-- fetchly-release-owner:(\{[^\n]*\}) -->$/.exec(release.body || '');
    if (!match) return false;
    try {
      const marker = JSON.parse(match[1]);
      return marker.owner === owner && marker.repo === repo && marker.image === imageName &&
        marker.version === version && typeof marker.run === 'string' && /^[1-9][0-9]*$/.test(marker.run);
    } catch {
      return false;
    }
  };
  const listReleases = () => github.paginate(github.rest.repos.listReleases, { owner, repo, per_page: 100 });
  const select = (releases, tag) => {
    const matches = releases.filter(r => r.tag_name === tag);
    if (matches.length > 1) throw new Error('Multiple releases exist for ' + tag + '; resolve them manually.');
    const found = matches[0];
    if (found && (!Number.isSafeInteger(found.id) || found.id <= 0 || typeof found.draft !== 'boolean')) {
      throw new Error('Invalid release identity for ' + tag);
    }
    return found;
  };
  const listed = await listReleases();
  const original = select(listed, tagName);
  const staged = select(listed, stagedTag);
  if (staged && (!staged.draft || (original && original.draft))) {
    throw new Error('Conflicting replacement release; resolve it manually.');
  }
  if ((staged && !ownsDraft(staged)) || (original && original.draft && !ownsDraft(original))) {
    throw new Error('Replacement draft ownership is not verified; nothing will be modified.');
  }
  const expectedAssets = arches.map(arch => `trivy-${arch}.json`).sort();
  const sha256 = data => 'sha256:' + createHash('sha256').update(data).digest('hex');
  const reports = new Map();
  const attachFailures = [];
  for (const arch of arches) {
    const assetName = `trivy-${arch}.json`;
    const file = path.join('trivy-reports', `trivy-findings-${arch}`, assetName);
    try {
      const data = fs.readFileSync(file);
      const verdict = parseTrivyStatus(arch);
      if (!verdict.startsWith('✅') && !verdict.startsWith('⚠️')) {
        throw new Error('report is unusable, not attaching it: ' + verdict);
      }
      reports.set(assetName, {data, digest: sha256(data)});
    } catch (err) {
      attachFailures.push(assetName + ': ' + err.message);
      error('Could not attach ' + assetName + ': ' + err.message);
    }
  }
  const listAssets = release => github.paginate(github.rest.repos.listReleaseAssets, {
    owner, repo, release_id: release.id, per_page: 100
  });
  const matchesAsset = async asset => {
    const expected = reports.get(asset.name);
    if (!expected || asset.state !== 'uploaded' || asset.size !== expected.data.length ||
        !Number.isSafeInteger(asset.id) || asset.id <= 0) return false;
    if (asset.digest != null && asset.digest !== expected.digest) return false;
    const {data} = await github.rest.repos.getReleaseAsset({
      owner, repo, asset_id: asset.id, headers: {accept: 'application/octet-stream'}
    });
    if (!Buffer.isBuffer(data) && !(data instanceof ArrayBuffer) && !ArrayBuffer.isView(data)) {
      throw new Error('Asset download did not return binary content: ' + asset.name);
    }
    const bytes = ArrayBuffer.isView(data)
      ? Buffer.from(data.buffer, data.byteOffset, data.byteLength) : Buffer.from(data);
    return bytes.length === expected.data.length && sha256(bytes) === expected.digest;
  };
  const verifyAssets = async release => {
    const assets = await listAssets(release);
    if (assets.map(a => a.name).sort().join('|') !== expectedAssets.join('|')) return null;
    for (const asset of assets) if (!await matchesAsset(asset)) return null;
    return assets;
  };
  const metadataMatches = release => release.name === 'fetchly ' + version && release.body === body &&
    release.prerelease === isPrerelease;
  const identity = release => release && JSON.stringify({
    id: release.id, tag: release.tag_name, draft: release.draft, name: release.name, body: release.body,
    prerelease: release.prerelease, immutable: release.immutable, updated: release.updated_at,
    assets: (release.assets || []).map(a => [a.id, a.name, a.size, a.state, a.digest]).sort((a, b) => a[0] - b[0])
  });
  if (original && !original.draft && !staged && !attachFailures.length &&
      metadataMatches(original) && await verifyAssets(original)) {
    info('Published release already contains the current notes and report bytes.');
    return;
  }
  if (original && !original.draft && original.immutable === true) {
    throw new Error('Cannot replace an immutable release; no release was changed.');
  }
  let release = staged || (original && original.draft ? original : null);
  const draftTag = staged || (original && !original.draft) ? stagedTag : tagName;
  if (!release) {
    ({data: release} = await github.rest.repos.createRelease({
      owner, repo, tag_name: draftTag, name: 'fetchly ' + version, body,
      draft: true, prerelease: isPrerelease
    }));
    if (!release || !Number.isSafeInteger(release.id) || release.id <= 0 || release.draft !== true ||
        release.tag_name !== draftTag || !metadataMatches(release) || (original && release.id === original.id)) {
      throw new Error('Created release is not the expected draft; nothing will be deleted.');
    }
    info('Created draft release ' + draftTag);
  } else if (!metadataMatches(release)) {
    await github.rest.repos.updateRelease({
      owner, repo, release_id: release.id, body, name: 'fetchly ' + version, prerelease: isPrerelease, draft: true
    });
  }
  const retained = new Set();
  for (const asset of await listAssets(release)) {
    if (!retained.has(asset.name) && await matchesAsset(asset)) {
      retained.add(asset.name);
    } else {
      await github.rest.repos.deleteReleaseAsset({owner, repo, asset_id: asset.id});
    }
  }
  // Try every current report; failed uploads keep the old release and a resumable draft.
  for (const [name, report] of reports) {
    if (retained.has(name)) continue;
    try {
      await github.rest.repos.uploadReleaseAsset({
        owner, repo, release_id: release.id, name, data: report.data,
        headers: {'content-type': 'application/json', 'content-length': report.data.length}
      });
      info('Attached ' + name);
    } catch (err) {
      attachFailures.push(name + ': ' + err.message);
      error('Could not attach ' + name + ': ' + err.message);
    }
  }
  const verifiedAssets = attachFailures.length ? null : await verifyAssets(release);
  if (!verifiedAssets) {
    error('Release stays a draft: report verification failed. ' + attachFailures.join('; '));
    core.setFailed('Release stays a draft because its assets did not pass verification.');
    return;
  }
  const current = await listReleases();
  const currentDraft = select(current, draftTag);
  const currentOriginal = select(current, tagName);
  const assetIdentity = assets => JSON.stringify(assets.map(a =>
    [a.id, a.name, a.size, a.state, a.digest ?? null]).sort((a, b) => a[0] - b[0]));
  if (!currentDraft || currentDraft.id !== release.id || !currentDraft.draft || !metadataMatches(currentDraft) ||
      !ownsDraft(currentDraft) || !Array.isArray(currentDraft.assets) ||
      assetIdentity(currentDraft.assets) !== assetIdentity(verifiedAssets) ||
      (draftTag !== tagName && identity(currentOriginal) !== identity(original))) {
    throw new Error('Release changed during staging; nothing will be deleted or published.');
  }
  for (const asset of currentDraft.assets) {
    if (!await matchesAsset(asset)) {
      throw new Error('Release report bytes changed during staging; nothing will be deleted or published.');
    }
  }
  if (original && !original.draft) {
    await github.rest.repos.deleteRelease({owner, repo, release_id: original.id});
    info('Deleted old release only after replacement verification.');
  }
  // Delete and publish are non-atomic; a failed publish leaves the verified staging draft for retry.
  const {data: published} = await github.rest.repos.updateRelease({
    owner, repo, release_id: release.id, tag_name: tagName, body, name: 'fetchly ' + version,
    prerelease: isPrerelease, draft: false, make_latest: makeLatest
  });
  if (!published || published.id !== release.id || published.draft !== false ||
      published.tag_name !== tagName || !metadataMatches(published)) {
    throw new Error('Published release did not match the verified replacement.');
  }
  info('Published release ' + tagName);
}
