#!/usr/bin/env python3
"""Native Cloud packaging and a verified, portable macOS release handoff."""
import argparse
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[2]
REPOSITORY = 'polobread/KeyKey'
sys.path.insert(0, str(ROOT / 'update'))
import channels
import metadata
import macos_release

RELEASE_WORKFLOW = 'KeyKey macOS Release'
TEST_WORKFLOW = 'KeyKey macOS Build & Package'
PUBLISH_WORKFLOW = '.github/workflows/publish-macos-cloud.yml'
ATTESTATION = 'macos-arm64.attestation.json'
NOTES = 'macOS 琦琦輸入法 {version} 正式更新。安裝需要管理員確認；完成後可返回桌面。使用新版前，請先儲存工作，自行登出 macOS 再登入，或重新開機，再選回琦琦試打。升級請保留原有輸入法項目。'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def api(endpoint):
    return json.loads(output('gh', 'api', f'repos/{REPOSITORY}/{endpoint}'))


def pinned_key():
    return json.loads((ROOT / 'update/config.json').read_text())['public_ed25519_key']


def release_entry(package, version, tag, source, minimum):
    return dict(target='macos-arm64', version=version, release_tag=tag, source_sha=source,
                tag_sha=source, file=str(package), minimum_system_version=minimum,
                notes=(NOTES.format(version=version) if channels.parse_version(version)[1] == 'stable' else
                       'macOS 琦琦輸入法更新。安裝需要管理員確認；完成後可返回桌面。使用新版前，請先儲存工作，自行登出 macOS 再登入，或重新開機，再選回琦琦試打。升級請保留原有輸入法項目。'))


def names(product_version):
    prefix = f'chichi77-KeyKey-{product_version}-macos'
    return dict(package=prefix + '-arm64.pkg.zip', report=prefix + '-cloud.json',
                notary=prefix + '-notarization.zip', info=prefix + '-build-info.json')


def source_context():
    version = macos_release.source_version(ROOT)
    source = output('git', '-C', str(ROOT), 'rev-parse', 'HEAD')
    require(os.environ.get('CI_COMMIT', source) == source, 'Cloud checkout commit differs')
    tag = os.environ.get('CI_TAG', '')
    release = os.environ.get('CI_WORKFLOW') == RELEASE_WORKFLOW
    if release:
        require(not os.environ.get('CI_PULL_REQUEST_NUMBER'), 'PRs cannot sign release packages')
        clean = subprocess.run(['git', '-C', str(ROOT), 'diff', '--quiet', 'HEAD', '--',
                                'Source', 'Installer', 'update', 'DataSource'], capture_output=True)
        require(clean.returncode == 0, 'Tracked release source differs from its tag commit')
        require(tag.startswith('v'), 'The release workflow requires a release tag')
        channels.release_version(tag, version)
        refs = output('git', '-C', str(ROOT), 'ls-remote', 'origin', f'refs/tags/{tag}', f'refs/tags/{tag}^{{}}').splitlines()
        require(refs and refs[-1].split()[0] == source, 'Remote release tag differs from Cloud checkout')
        request = Request(f'https://api.github.com/repos/{REPOSITORY}/compare/{source}...master',
                          headers={'Accept': 'application/vnd.github+json'})
        with urlopen(request, timeout=30) as response:
            comparison = json.load(response)
        require(comparison.get('status') in ('ahead', 'identical') and
                comparison.get('merge_base_commit', {}).get('sha') == source,
                'Release source has not been merged into reviewed master')
    return version, source, tag if release else ''


@contextmanager
def signing_environment(scratch):
    """Import existing Developer ID identities into a disposable Cloud keychain."""
    required = ('APPLE_DEVELOPER_ID_P12', 'APPLE_DEVELOPER_ID_P12_PASSWORD',
                'APPLE_ID', 'APPLE_TEAM_ID', 'APPLE_APP_SPECIFIC_PASSWORD')
    require(all(os.environ.get(name) for name in required), 'Missing Cloud Apple signing/notarization Secrets')
    keychain = scratch / 'signing.keychain-db'
    p12 = scratch / 'certificates.p12'
    p12.write_bytes(base64.b64decode(os.environ['APPLE_DEVELOPER_ID_P12'], validate=True))
    p12.chmod(0o600)
    password = secrets.token_urlsafe(32)
    original_keychains = shlex.split(output('security', 'list-keychains', '-d', 'user'))
    # Do not expose command arguments or credential-bearing diagnostics on failure.
    def private_run(*args):
        result = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        require(result.returncode == 0, 'Cloud signing credential setup failed')
    try:
        private_run('security', 'create-keychain', '-p', password, str(keychain))
        private_run('security', 'unlock-keychain', '-p', password, str(keychain))
        private_run('security', 'set-keychain-settings', str(keychain))
        private_run('security', 'import', str(p12), '-k', str(keychain), '-P',
                    os.environ['APPLE_DEVELOPER_ID_P12_PASSWORD'], '-T', '/usr/bin/codesign', '-T', '/usr/bin/productbuild')
        p12.unlink()
        certificate = scratch / 'DeveloperIDCA.cer'
        with urlopen('https://www.apple.com/certificateauthority/DeveloperIDCA.cer', timeout=30) as src:
            certificate.write_bytes(src.read())
        private_run('security', 'import', str(certificate), '-k', str(keychain))
        private_run('security', 'set-key-partition-list', '-S', 'apple-tool:,apple:', '-s', '-k', password, str(keychain))
        private_run('security', 'list-keychains', '-d', 'user', '-s', str(keychain))
        application = output('security', 'find-identity', '-p', 'codesigning', '-v', str(keychain))
        installer = output('security', 'find-identity', '-v', str(keychain))
        app = re.search(r'"(Developer ID Application:[^"]+)"', application)
        pkg = re.search(r'"(Developer ID Installer:[^"]+)"', installer)
        require(app and pkg, 'Both Developer ID Application and Installer identities are required')
        team = os.environ['APPLE_TEAM_ID']
        require(app[1].endswith(f'({team})') and pkg[1].endswith(f'({team})'), 'Developer ID team differs')
        private_run('xcrun', 'notarytool', 'store-credentials', 'keykey-cloud', '--apple-id', os.environ['APPLE_ID'],
                    '--team-id', team, '--password', os.environ['APPLE_APP_SPECIFIC_PASSWORD'], '--keychain', str(keychain))
        env = dict(os.environ, KEYCHAIN=str(keychain), DEVELOPER_ID_APPLICATION=app[1],
                   DEVELOPER_ID_INSTALLER=pkg[1], NOTARY_PROFILE='keykey-cloud',
                   NOTARY_LOG_DIR=str(scratch / 'notary'))
        yield env
    finally:
        p12.unlink(missing_ok=True)
        subprocess.run(['security', 'list-keychains', '-d', 'user', '-s', *original_keychains],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(['security', 'delete-keychain', str(keychain)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def inspect_package(package, version, public_key):
    """Check the actual signed payload; this function is only run on macOS."""
    require(sys.platform == 'darwin', 'Native package verification requires macOS')
    metadata.verify_platform_package(dict(target='macos-arm64', file=str(package), version=version))
    with tempfile.TemporaryDirectory(prefix='keykey-cloud-payload-') as directory:
        scratch = Path(directory)
        with zipfile.ZipFile(package) as bundle:
            packages = [name for name in bundle.namelist() if '/' not in name and name.endswith('.pkg')]
            require(len(packages) == 1, 'Expected one root PKG')
            flat = scratch / 'release.pkg'
            with bundle.open(packages[0]) as src, flat.open('wb') as dst:
                shutil.copyfileobj(src, dst)
        signature = output('pkgutil', '--check-signature', str(flat))
        team = os.environ['APPLE_TEAM_ID']
        require('Developer ID Installer:' in signature and f'({team})' in signature, 'Installer signing team differs')
        subprocess.run(['pkgutil', '--expand-full', str(flat), str(scratch / 'expanded')], check=True)
        apps = list((scratch / 'expanded').glob('*/Payload/Library/Input Methods/chichi77 KeyKey.app'))
        require(len(apps) == 1, 'Expected the fixed-location IMK payload')
        app = apps[0]
        info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
        base = channels.parse_version(version)[0]
        require(info.get('CFBundleIdentifier') == 'io.github.polobread.inputmethod.chichi77' and
                info.get('CFBundleVersion') == channels.native_version(version) and
                info.get('CFBundleShortVersionString') == base and info.get('SUPublicEDKey') == public_key,
                'Packaged app identity, version or update key differs')
        for helper in ('Preferences', 'PhraseEditor', 'InstallerHelp'):
            child = plistlib.loads((app / f'Contents/SharedSupport/{helper}.app/Contents/Info.plist').read_bytes())
            require(child.get('CFBundleVersion') == child.get('CFBundleShortVersionString') == base,
                    'Packaged helper version differs')
        require(output('lipo', '-archs', str(app / 'Contents/MacOS/chichi77 KeyKey')) == 'arm64', 'Expected arm64-only payload')
        subprocess.run(['codesign', '--verify', '--deep', '--strict', str(app)], check=True)
        identity = subprocess.run(['codesign', '-dv', '--verbose=4', str(app)], capture_output=True, text=True, check=True)
        require(f'TeamIdentifier={team}' in identity.stderr and 'Authority=Developer ID Application:' in identity.stderr,
                'App signing team differs')
        subprocess.run(['spctl', '--assess', '--type', 'execute', '--verbose=2', str(app)], check=True)
        for relative in ('Contents/Resources/Databases/KeyKey.db', 'Contents/Resources/GuanyinmaNotices.txt'):
            require((app / relative).is_file(), 'Packaged model or notices missing')
        require(metadata.digest(app / 'Contents/Resources/Databases/KeyKey.db') ==
                metadata.digest(ROOT / 'Source/Distributions/Takao/CookedDatabase/KeyKey.db'), 'Packaged model differs')
        minimum = info['LSMinimumSystemVersion']
        require(re.fullmatch(r'\d+\.\d+(?:\.\d+)?', minimum), 'Invalid minimum macOS version')
        return minimum if minimum.count('.') == 2 else minimum + '.0'


def produce(app, directory, openssl):
    product, source, tag = source_context()
    require(sys.platform == 'darwin' and tag, 'Formal packaging requires the tagged macOS Cloud release workflow')
    build_id = str(uuid.UUID(os.environ['CI_BUILD_ID']))
    workflow_id = str(uuid.UUID(os.environ['CI_WORKFLOW_ID']))
    product_id = str(uuid.UUID(os.environ['CI_PRODUCT_ID']))
    require(os.environ.get('CI_XCODEBUILD_ACTION') == 'archive' and os.environ.get('CI_XCODEBUILD_EXIT_CODE') == '0',
            'A successful Cloud Archive action is required')
    version = channels.release_version(tag, product)
    directory.mkdir(parents=True, exist_ok=False)
    files = names(product)
    package = directory / files['package']
    public = pinned_key()
    with tempfile.TemporaryDirectory(prefix='keykey-cloud-sign-') as temp:
        scratch = Path(temp)
        key = scratch / 'update.pem'
        require(os.environ.get('UPDATE_ED25519_PRIVATE_KEY_PEM'), 'Missing Cloud attestation signing Secret')
        key.write_text(os.environ['UPDATE_ED25519_PRIVATE_KEY_PEM'])
        key.chmod(0o600)
        require(metadata.public_key(key, openssl) == public, 'Attestation key differs from the reviewed update key')
        with signing_environment(scratch) as env:
            try:
                subprocess.run(['bash', 'build.sh', str(app)], cwd=ROOT / 'Installer', env=env, check=True)
            except subprocess.CalledProcessError:
                logs = scratch / 'notary'
                if logs.is_dir():
                    diagnostic = directory / files['notary']
                    with zipfile.ZipFile(diagnostic, 'w', zipfile.ZIP_DEFLATED) as archive:
                        for path in sorted(logs.rglob('*')):
                            if path.is_file():
                                archive.write(path, path.relative_to(logs).as_posix())
                    try:
                        put_private(diagnostic, source, build_id, 'notarization-failure.zip')
                        print('Notarization failure diagnostics retained in private Cloud staging.')
                    except Exception:
                        print('Could not upload rejection diagnostics; consult the Cloud build log.', file=sys.stderr)
                raise
            shutil.copyfile(ROOT / 'Installer/chichi77KeyKey.pkg.zip', package)
            submissions = list((scratch / 'notary').glob('submission-*/submit.json'))
            require(len(submissions) == 1, 'Expected one notarization response')
            notary = json.loads(submissions[0].read_text())
            require(notary.get('status') == 'Accepted', 'Notarization was not Accepted')
            notary_id = str(uuid.UUID(notary['id']))
            minimum = inspect_package(package, version, public)
            with zipfile.ZipFile(directory / files['notary'], 'w', zipfile.ZIP_DEFLATED) as bundle:
                for path in sorted((scratch / 'notary').rglob('*')):
                    if path.is_file():
                        bundle.write(path, path.relative_to(scratch / 'notary').as_posix())
        (directory / (files['package'] + '.sha256')).write_text(f'{metadata.digest(package)}  {files["package"]}\n')
        entry = release_entry(package, version, tag, source, minimum)
        metadata.attest(dict(schema_version=1, channel=channels.parse_version(version)[1], releases=[entry]),
                        key, scratch / 'attestation', public, openssl)
        for path in (scratch / 'attestation').iterdir():
            shutil.copyfile(path, directory / path.name)
        assets = [files['package'], files['package'] + '.sha256', ATTESTATION, ATTESTATION + '.sig', files['notary']]
        report = dict(schema_version=1, producer='xcode-cloud', repository=REPOSITORY, source_sha=source,
                      tag_sha=source, release_tag=tag, product_version=product, version=version,
                      architecture='arm64', cloud_build_id=build_id, cloud_build_number=os.environ['CI_BUILD_NUMBER'],
                      cloud_workflow_id=workflow_id, cloud_product_id=product_id,
                      package_signature='developer-id', notarization_id=notary_id, notarization_status='Accepted',
                      minimum_system_version=minimum, release={k: v for k, v in entry.items() if k != 'file'},
                      database_sha256=metadata.digest(ROOT / 'Source/Distributions/Takao/CookedDatabase/KeyKey.db'),
                      model_manifest_sha256=metadata.digest(ROOT / 'DataSource/AISyntheticBigram/smart-mandarin-model-manifest.json'),
                      assets=[dict(name=name, size=(directory / name).stat().st_size, sha256=metadata.digest(directory / name)) for name in assets])
        report_path = directory / files['report']
        write_json(report_path, report)
        report_path.with_suffix('.json.sig').write_text(metadata.sign(report_path, key, openssl) + '\n')
    artifact = directory / 'keykey-macos-cloud-artifacts.zip'
    with zipfile.ZipFile(artifact, 'w', zipfile.ZIP_STORED) as bundle:
        for name in [*assets, files['report'], files['report'] + '.sig']:
            bundle.write(directory / name, name)
    print(f'Signed and notarized macOS Cloud bundle: {artifact}; SHA-256 {metadata.digest(artifact)}')
    return report, artifact


def extract_bundle(bundle, directory):
    require(not directory.exists(), 'Use a fresh handoff directory')
    with zipfile.ZipFile(bundle) as archive:
        entries = archive.infolist()
        require(len(entries) == 7 and len({row.filename for row in entries}) == 7, 'Unexpected Cloud bundle member count')
        require(sum(row.file_size for row in entries) <= 512 * 1024 * 1024, 'Cloud bundle exceeds the size limit')
        for row in entries:
            require('/' not in row.filename and '\\' not in row.filename and row.filename not in ('.', '..') and
                    not row.is_dir() and (row.external_attr >> 16) & 0o170000 != 0o120000,
                    'Cloud bundle contains an unsafe entry')
        directory.mkdir(parents=True)
        for row in entries:
            with archive.open(row) as src, (directory / row.filename).open('xb') as dst:
                shutil.copyfileobj(src, dst)


def verify_report(directory, tag, source, build_id, openssl, expected_workflow=None):
    product = channels.parse_version(tag.removeprefix('v'))[0]
    require(tag.startswith('v') and re.fullmatch(r'[a-f0-9]{40}', source), 'Invalid release tag or source')
    files = names(product)
    path = directory / files['report']
    require(path.stat().st_size <= 65536, 'Cloud report exceeds the size limit')
    metadata.verify(path, path.with_suffix('.json.sig').read_text().strip(), pinned_key(), openssl)
    report = json.loads(path.read_text())
    require(report.get('schema_version') == 1 and report.get('producer') == 'xcode-cloud' and
            report.get('repository') == REPOSITORY and report.get('source_sha') == report.get('tag_sha') == source and
            report.get('release_tag') == tag and report.get('version') == tag[1:] and
            report.get('product_version') == product and report.get('architecture') == 'arm64' and
            report.get('cloud_build_id') == str(uuid.UUID(build_id)) and
            report.get('package_signature') == 'developer-id' and report.get('notarization_status') == 'Accepted',
            'Signed Cloud report does not match the requested release/build')
    uuid.UUID(report['notarization_id'])
    if expected_workflow:
        require(report['cloud_workflow_id'] == str(uuid.UUID(expected_workflow)), 'Unapproved Cloud release workflow')
    expected = {files['package'], files['package'] + '.sha256', ATTESTATION, ATTESTATION + '.sig', files['notary']}
    records = report['assets']
    require(len(records) == len(expected) and {r['name'] for r in records} == expected, 'Unexpected signed Cloud asset set')
    for row in records:
        asset = directory / row['name']
        require(asset.is_file() and not asset.is_symlink() and asset.stat().st_size == row['size'] > 0 and
                metadata.digest(asset) == row['sha256'], 'Cloud asset differs from its signed record')
    package = directory / files['package']
    require((directory / (files['package'] + '.sha256')).read_text().strip() == f'{metadata.digest(package)}  {package.name}',
            'Cloud checksum file differs')
    entry = release_entry(package, tag[1:], tag, source, report['minimum_system_version'])
    require(report['release'] == {k: v for k, v in entry.items() if k != 'file'}, 'Cloud release attestation context differs')
    metadata.verify_attestation(entry, directory, pinned_key(), openssl)
    return report


def asc_token():
    # Apple's documented ES256 JWT, using the maintained cryptography library.
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    def encoded(value):
        return base64.urlsafe_b64encode(json.dumps(value, separators=(',', ':')).encode()).rstrip(b'=')
    now = int(time.time())
    header = encoded(dict(alg='ES256', kid=os.environ['APP_STORE_CONNECT_KEY_ID'], typ='JWT'))
    payload = encoded(dict(iss=os.environ['APP_STORE_CONNECT_ISSUER_ID'], iat=now - 30,
                           exp=now + 600, aud='appstoreconnect-v1'))
    message = header + b'.' + payload
    key = serialization.load_pem_private_key(os.environ['APP_STORE_CONNECT_PRIVATE_KEY'].encode(), password=None)
    require(isinstance(key, ec.EllipticCurvePrivateKey) and isinstance(key.curve, ec.SECP256R1), 'ASC requires a P-256 API key')
    r, s = decode_dss_signature(key.sign(message, ec.ECDSA(hashes.SHA256())))
    return (message + b'.' + base64.urlsafe_b64encode(r.to_bytes(32, 'big') + s.to_bytes(32, 'big')).rstrip(b'=')).decode()


def asc_request(endpoint, body=None):
    require(endpoint.startswith('/v1/') or endpoint.startswith('https://api.appstoreconnect.apple.com/v1/'),
            'Unexpected App Store Connect API URL')
    url = endpoint if endpoint.startswith('https://') else 'https://api.appstoreconnect.apple.com' + endpoint
    request = Request(url, data=json.dumps(body).encode() if body is not None else None,
                      headers={'Authorization': 'Bearer ' + asc_token(), 'Accept': 'application/json',
                               'Content-Type': 'application/json'}, method='POST' if body is not None else 'GET')
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def tag_source(tag):
    require(tag.startswith('v'), 'A release version tag is required')
    channels.parse_version(tag[1:])
    source = api(f'git/ref/tags/{tag}')['object']
    for _ in range(4):
        if source['type'] == 'commit':
            require(re.fullmatch(r'[a-f0-9]{40}', source['sha']), 'Invalid source commit')
            return source['sha']
        require(source['type'] == 'tag', 'Invalid release tag')
        source = api('git/tags/' + source['sha'])['object']
    raise ValueError('Release tag nesting limit exceeded')


def start(tag):
    require(os.environ.get('GITHUB_REPOSITORY') == REPOSITORY and
            os.environ.get('GITHUB_EVENT_NAME') in ('release', 'workflow_dispatch'),
            'Cloud release start requires the official GitHub release workflow')
    source = tag_source(tag)
    release = api(f'releases/tags/{tag}')
    require(not release.get('draft') and release.get('prerelease') == (channels.parse_version(tag[1:])[1] == 'beta'),
            'A matching published Release is required')
    package = names(channels.parse_version(tag[1:])[0])['package']
    require(not any(row['name'] == package for row in release['assets']),
            'Release already contains macOS; reuse its original Cloud handoff instead of rebuilding')
    comparison = api(f'compare/{source}...master')
    require(comparison.get('status') in ('ahead', 'identical') and comparison.get('merge_base_commit', {}).get('sha') == source,
            'Release source has not been merged into master')
    workflow_id = str(uuid.UUID(os.environ['KEYKEY_MACOS_RELEASE_WORKFLOW_ID']))
    product_id = str(uuid.UUID(os.environ['KEYKEY_MACOS_CLOUD_PRODUCT_ID']))
    workflow = asc_request('/v1/ciWorkflows/' + workflow_id + '?include=repository,product')['data']
    require(workflow['attributes'].get('isEnabled') and workflow['relationships']['product']['data']['id'] == product_id,
            'Cloud release workflow is disabled or belongs to another product')
    repository_id = workflow['relationships']['repository']['data']['id']
    repository = asc_request('/v1/scmRepositories/' + repository_id)['data']['attributes']
    require(repository.get('httpCloneUrl', '').removesuffix('.git').rstrip('/') == f'https://github.com/{REPOSITORY}',
            'Cloud workflow uses another repository')
    endpoint = f'/v1/scmRepositories/{repository_id}/gitReferences?limit=200'
    references = []
    for _ in range(50):
        page = asc_request(endpoint)
        references.extend(row for row in page['data'] if row['attributes'].get('canonicalName') == 'refs/tags/' + tag and
                          row['attributes'].get('kind') == 'TAG' and not row['attributes'].get('isDeleted'))
        endpoint = page.get('links', {}).get('next')
        if not endpoint:
            break
    require(not endpoint and len(references) == 1, 'Cloud cannot uniquely resolve the release tag')
    reference = references[0]['id']
    recent = asc_request(f'/v1/ciWorkflows/{workflow_id}/buildRuns?limit=20&include=sourceBranchOrTag')['data']
    for row in recent:
        if (row['attributes'].get('executionProgress') in ('PENDING', 'RUNNING') and
                (row['relationships'].get('sourceBranchOrTag', {}).get('data') or {}).get('id') == reference):
            print('Cloud release is already running: ' + row['id'])
            return
    body = dict(data=dict(type='ciBuildRuns', relationships=dict(
        workflow=dict(data=dict(type='ciWorkflows', id=workflow_id)),
        sourceBranchOrTag=dict(data=dict(type='scmGitReferences', id=reference)))))
    created = asc_request('/v1/ciBuildRuns', body)['data']
    print('Started tagged macOS Cloud release build: ' + str(uuid.UUID(created['id'])))


def validate_cloud_status(data, report, workflow, product):
    require(data.get('id', '').lower() == report['cloud_build_id'].lower(), 'Cloud build ID differs')
    attributes = data['attributes']
    relations = data['relationships']
    require(attributes.get('sourceCommit', {}).get('commitSha') == report['source_sha'] and
            attributes.get('isPullRequestBuild') is False and
            str(uuid.UUID(relations['workflow']['data']['id'])) == workflow == report['cloud_workflow_id'] and
            str(uuid.UUID(relations['product']['data']['id'])) == product == report['cloud_product_id'], 'Cloud build provenance differs')
    progress = attributes.get('executionProgress')
    if progress != 'COMPLETE':
        require(progress in ('PENDING', 'RUNNING'), 'Unknown Cloud build progress')
        return False
    require(attributes.get('completionStatus') == 'SUCCEEDED', 'Cloud build did not succeed')
    return True


def wait_for_cloud(report, timeout=600):
    workflow = str(uuid.UUID(os.environ['KEYKEY_MACOS_RELEASE_WORKFLOW_ID']))
    product = str(uuid.UUID(os.environ['KEYKEY_MACOS_CLOUD_PRODUCT_ID']))
    deadline = time.monotonic() + timeout
    while True:
        data = asc_request('/v1/ciBuildRuns/' + report['cloud_build_id'] + '?include=workflow,product')['data']
        if validate_cloud_status(data, report, workflow, product):
            return
        require(time.monotonic() < deadline, 'Cloud build has not completed; retry after completion')
        time.sleep(10)


def publish(directory, tag, build_id, openssl):
    require(os.environ.get('GITHUB_REPOSITORY') == REPOSITORY and os.environ.get('GITHUB_REF') == 'refs/heads/master' and
            os.environ.get('GITHUB_EVENT_NAME') == 'workflow_dispatch', 'Cloud publication requires reviewed master')
    source = tag_source(tag)
    comparison = api(f'compare/{source}...master')
    require(comparison.get('status') in ('ahead', 'identical') and comparison.get('merge_base_commit', {}).get('sha') == source,
            'Release source is not part of reviewed master')
    report = verify_report(directory, tag, source, build_id, openssl, os.environ['KEYKEY_MACOS_RELEASE_WORKFLOW_ID'])
    wait_for_cloud(report)
    release = api(f'releases/tags/{tag}')
    require(not release.get('draft') and release.get('prerelease') == (channels.parse_version(tag[1:])[1] == 'beta'),
            'Publish the matching stable Release or beta Pre-release first')
    files = names(report['product_version'])
    assets = [directory / r['name'] for r in report['assets']] + [directory / files['report'], directory / (files['report'] + '.sig')]
    existing = {row['name']: row for row in release['assets']}
    for path in assets:
        if path.name in existing:
            row = existing[path.name]
            require(row.get('digest') == 'sha256:' + metadata.digest(path) and row['size'] == path.stat().st_size,
                    'Existing Release asset differs; refusing replacement')
    for path in assets:
        if path.name not in existing:
            subprocess.run(['gh', 'release', 'upload', tag, '--repo', REPOSITORY, str(path)], check=True)
    info = dict(platform='macos', version=report['product_version'], release_version=tag[1:], release_tag=tag,
                source_sha=source, tag_sha=source, update_channel=channels.parse_version(tag[1:])[1],
                run_url=f'https://github.com/{REPOSITORY}/actions/runs/{os.environ["GITHUB_RUN_ID"]}',
                run_attempt=os.environ['GITHUB_RUN_ATTEMPT'], tooling_sha=output('git', 'rev-parse', 'HEAD'),
                cloud=dict(build_id=build_id, workflow_id=report['cloud_workflow_id'], product_id=report['cloud_product_id'],
                           report=files['report'], report_sha256=metadata.digest(directory / files['report'])),
                assets=[dict(name=path.name, size=path.stat().st_size, sha256=metadata.digest(path)) for path in assets])
    if files['info'] in existing:
        previous = api(f'releases/assets/{existing[files["info"]]["id"]}')
        # The public build-info is refreshed only for the identical Cloud build and package.
        with urlopen(Request(previous['browser_download_url']), timeout=60) as response:
            old = json.load(response)
        require(old.get('source_sha') == source and old.get('cloud', {}).get('report_sha256') == info['cloud']['report_sha256'],
                'Existing build-info belongs to different Cloud bytes')
    write_json(directory / files['info'], info)
    subprocess.run(['gh', 'release', 'upload', tag, '--repo', REPOSITORY, '--clobber', str(directory / files['info'])], check=True)
    for path in [*assets, directory / files['info']]:
        record = api(f'releases/tags/{tag}')
        remote = next(row for row in record['assets'] if row['name'] == path.name)
        require(remote.get('digest') == 'sha256:' + metadata.digest(path) and remote['size'] == path.stat().st_size,
                'GitHub Release readback digest differs')
    write_json(directory / 'publication.json', dict(release_tag=tag, cloud_build_id=build_id))
    print(f'Published and verified macOS {tag} from Cloud build {build_id}.')


def put_private(artifact, source, build_id, name):
    key = f'macos/{source}/{build_id}/{name}'
    env = dict(os.environ, AWS_ACCESS_KEY_ID=os.environ['KEYKEY_MACOS_AWS_ACCESS_KEY_ID'],
               AWS_SECRET_ACCESS_KEY=os.environ['KEYKEY_MACOS_AWS_SECRET_ACCESS_KEY'],
               AWS_DEFAULT_REGION=os.environ.get('KEYKEY_MACOS_AWS_REGION', 'ap-east-2'))
    env.pop('AWS_SESSION_TOKEN', None)
    env.pop('AWS_PROFILE', None)
    result = subprocess.run(['aws', 's3api', 'put-object', '--bucket', os.environ['KEYKEY_MACOS_UPLOAD_BUCKET'],
                             '--key', key, '--body', str(artifact), '--if-none-match', '*', '--checksum-algorithm', 'SHA256',
                             '--server-side-encryption', 'AES256', '--no-cli-pager'], env=env, capture_output=True)
    require(result.returncode == 0, 'Private Cloud artifact upload failed; no publication was requested')


def upload_and_notify(report, artifact):
    put_private(artifact, report['source_sha'], report['cloud_build_id'], 'keykey-macos-cloud-artifacts.zip')
    try:
        request = Request(f'https://api.github.com/repos/{REPOSITORY}/actions/workflows/publish-macos-cloud.yml/dispatches',
                          data=json.dumps(dict(ref='master', inputs=dict(release_tag=report['release_tag'],
                                          cloud_build_id=report['cloud_build_id'], source_sha=report['source_sha']))).encode(),
                          headers={'Authorization': 'Bearer ' + os.environ['KEYKEY_MACOS_GITHUB_ACTIONS_TOKEN'],
                                   'Accept': 'application/vnd.github+json', 'Content-Type': 'application/json'}, method='POST')
        with urlopen(request, timeout=30) as response:
            require(response.status == 204, 'Publisher request was not accepted')
    except (OSError, ValueError, KeyError):
        # The package is already verified and retained. A notification outage must
        # not make Apple mark that build failed and prevent a manual handoff.
        print(f'Publication notification unavailable. Run Publish macOS Cloud manually: '
              f'tag {report["release_tag"]}, source {report["source_sha"]}, Cloud build {report["cloud_build_id"]}.', file=sys.stderr)
        return
    print('Private artifact uploaded; the official publisher will require the maintainer-published Release.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('source', 'produce', 'publish', 'start'))
    parser.add_argument('--app', type=Path)
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--bundle', type=Path)
    parser.add_argument('--tag')
    parser.add_argument('--build-id')
    parser.add_argument('--openssl', default=os.environ.get('KEYKEY_TEST_OPENSSL', 'openssl'))
    args = parser.parse_args()
    if args.command == 'source':
        source_context()
    elif args.command == 'start':
        start(args.tag)
    elif args.command == 'produce':
        report, artifact = produce(args.app, args.directory, args.openssl)
        upload_and_notify(report, artifact)
    else:
        extract_bundle(args.bundle, args.directory)
        publish(args.directory, args.tag, args.build_id, args.openssl)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        # HTTP errors and subprocess exceptions can carry sensitive request arguments.
        print(str(error) if isinstance(error, ValueError) else f'macOS Cloud operation failed ({type(error).__name__})', file=sys.stderr)
        raise SystemExit(1)
