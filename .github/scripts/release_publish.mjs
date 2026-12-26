// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0

import { execFileSync } from 'node:child_process';
import * as fs from 'node:fs';
import path from 'node:path';

const help = {
  description: 'Verify published releases or replace interrupted drafts, attach reports, and publish.',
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
    '', '### Changelog', changelogSection || '_No matching CHANGELOG entry found for this version._'
  ].join('\n');

  const owner = context.repo.owner;
  const repo = context.repo.repo;
  // Published releases are immutable here; only interrupted drafts may be repaired.
  const makeLatest = !isPrerelease && latestPublished ? 'true' : 'false';
  const stale = (await github.paginate(github.rest.repos.listReleases, { owner, repo, per_page: 100 }))
    .filter(r => r.tag_name === tagName);
  const expectedAssets = arches.map(arch => `trivy-${arch}.json`).sort();
  const published = stale.filter(r => !r.draft);
  if (published.length) {
    const attached = (await github.paginate(github.rest.repos.listReleaseAssets, {
      owner, repo, release_id: published[0].id, per_page: 100
    })).map(a => a.name).sort();
    if (published.length !== 1 || attached.join('|') !== expectedAssets.join('|')) {
      core.setFailed('Published release assets differ; refusing to modify the published release.');
    }
    return;
  }
  for (const old of stale) {
    if (old.draft !== true) throw new Error('Refusing to delete a release that is not a draft.');
    await github.rest.repos.deleteRelease({ owner, repo, release_id: old.id });
    info('Deleted existing draft release ' + old.id + ' for ' + tagName);
  }
  const { data: release } = await github.rest.repos.createRelease({
    owner, repo, tag_name: tagName, name: 'fetchly ' + version, body,
    draft: true, prerelease: isPrerelease, make_latest: makeLatest
  });
  info('Created draft release ' + tagName);

  // All architectures are tried before checking assets; a partial upload must leave a draft.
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
      await github.rest.repos.uploadReleaseAsset({
        owner, repo, release_id: release.id, name: assetName, data,
        headers: { 'content-type': 'application/json', 'content-length': data.length }
      });
      info('Attached ' + assetName);
    } catch (err) {
      attachFailures.push(assetName + ': ' + err.message);
      error('Could not attach ' + assetName + ': ' + err.message);
    }
  }
  const attached = (await github.paginate(github.rest.repos.listReleaseAssets, {
    owner, repo, release_id: release.id, per_page: 100
  })).map(a => a.name).sort();
  if (attachFailures.length > 0 || attached.join('|') !== expectedAssets.join('|')) {
    error('Release stays a draft, assets are not as expected (' + expectedAssets.join(', ') + '; found ' +
      (attached.join(', ') || 'none') + ')' + (attachFailures.length ? ': ' + attachFailures.join('; ') : ''));
    core.setFailed('Release stays a draft because its assets did not pass verification.');
    return;
  }
  await github.rest.repos.updateRelease({ owner, repo, release_id: release.id, draft: false, make_latest: makeLatest });
  info('Published release ' + tagName);
}
