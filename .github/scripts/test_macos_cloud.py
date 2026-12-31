"""Release trust boundaries for the native Cloud -> Ubuntu handoff."""
import base64
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'Source/ci_scripts'))
import macos_cloud as cloud

SOURCE = 'a' * 40
BUILD = '11111111-1111-4111-8111-111111111111'
WORKFLOW = '22222222-2222-4222-8222-222222222222'
PRODUCT = '33333333-3333-4333-8333-333333333333'
OPENSSL = os.environ.get('KEYKEY_TEST_OPENSSL', 'openssl')


class CloudHandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.key = self.root / 'key.pem'
        subprocess.run([OPENSSL, 'genpkey', '-algorithm', 'ED25519', '-out', str(self.key)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.public = cloud.metadata.public_key(self.key, OPENSSL)
        self.addCleanup(patch.stopall)
        patch.object(cloud, 'pinned_key', return_value=self.public).start()
        self.directory = self.root / 'handoff'
        self.directory.mkdir()
        self.files = cloud.names('1.3.7')
        package = self.directory / self.files['package']
        package.write_bytes(b'isolated package fixture')
        (self.directory / (package.name + '.sha256')).write_text(f'{cloud.metadata.digest(package)}  {package.name}\n')
        (self.directory / self.files['notary']).write_bytes(b'notarization fixture')
        entry = cloud.release_entry(package, '1.3.7', 'v1.3.7', SOURCE, '15.0.0')
        with patch.object(cloud.metadata, 'verify_platform_package'):
            cloud.metadata.attest(dict(schema_version=1, channel='stable', releases=[entry]), self.key,
                                  self.root / 'attest', self.public, OPENSSL)
        for file in (self.root / 'attest').iterdir():
            shutil.copyfile(file, self.directory / file.name)
        assets = [package.name, package.name + '.sha256', cloud.ATTESTATION, cloud.ATTESTATION + '.sig', self.files['notary']]
        self.report = dict(schema_version=1, producer='xcode-cloud', repository=cloud.REPOSITORY,
                           source_sha=SOURCE, tag_sha=SOURCE, release_tag='v1.3.7', version='1.3.7', product_version='1.3.7',
                           architecture='arm64', cloud_build_id=BUILD, cloud_workflow_id=WORKFLOW, cloud_product_id=PRODUCT,
                           package_signature='developer-id', notarization_status='Accepted', notarization_id=BUILD,
                           minimum_system_version='15.0.0', release={k: v for k, v in entry.items() if k != 'file'},
                           assets=[dict(name=n, size=(self.directory / n).stat().st_size,
                                        sha256=cloud.metadata.digest(self.directory / n)) for n in assets])
        self.save_report(self.report)

    def save_report(self, report):
        path = self.directory / self.files['report']
        cloud.write_json(path, report)
        path.with_suffix('.json.sig').write_text(cloud.metadata.sign(path, self.key, OPENSSL))

    def verify(self, **kwargs):
        return cloud.verify_report(self.directory, kwargs.get('tag', 'v1.3.7'), kwargs.get('source', SOURCE),
                                   kwargs.get('build', BUILD), OPENSSL, kwargs.get('workflow', WORKFLOW))

    def test_signed_native_handoff_is_portable_and_exact(self):
        self.assertEqual(self.verify(), self.report)
        package = self.directory / self.files['package']
        with patch.object(cloud.metadata, 'verify_platform_package', side_effect=AssertionError('Native verification on receiver')):
            cloud.metadata.build(dict(schema_version=1, channel='stable', releases=[
                cloud.release_entry(package, '1.3.7', 'v1.3.7', SOURCE, '15.0.0')]),
                self.key, 'https://example.invalid/releases', self.root / 'signed', self.public, OPENSSL, self.directory)

    def test_wrong_build_source_workflow_and_version_are_rejected(self):
        for kwargs in (dict(source='b' * 40), dict(build=PRODUCT), dict(workflow=PRODUCT), dict(tag='v1.3.8')):
            with self.subTest(kwargs=kwargs), self.assertRaises((ValueError, FileNotFoundError)):
                self.verify(**kwargs)

    def test_signed_claims_cannot_remove_notarization_or_change_release_context(self):
        for field, value in (('notarization_status', 'Invalid'), ('package_signature', 'unsigned'),
                             ('repository', 'other/KeyKey'), ('release', dict(self.report['release'], notes='other notes'))):
            with self.subTest(field=field):
                self.save_report(dict(self.report, **{field: value}))
                with self.assertRaises(ValueError):
                    self.verify()
        self.save_report(self.report)

    def test_changed_package_and_changed_native_attestation_are_rejected(self):
        for name in (self.files['package'], cloud.ATTESTATION):
            path = self.directory / name
            before = path.read_bytes()
            path.write_bytes(before + b'changed')
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'signed record'):
                self.verify()
            path.write_bytes(before)

    def test_bundle_rejects_duplicate_paths_traversal_and_symlinks(self):
        good = self.root / 'good.zip'
        with zipfile.ZipFile(good, 'w') as bundle:
            for file in self.directory.iterdir():
                bundle.write(file, file.name)
        cloud.extract_bundle(good, self.root / 'received')
        self.assertEqual(cloud.verify_report(self.root / 'received', 'v1.3.7', SOURCE, BUILD, OPENSSL, WORKFLOW), self.report)
        for bad_name in ('../escape', '/absolute', 'dir/file', 'dir\\file'):
            bad = self.root / 'bad.zip'
            with zipfile.ZipFile(bad, 'w') as bundle:
                for i in range(6):
                    bundle.writestr(str(i), 'fixture')
                bundle.writestr(bad_name, 'fixture')
            with self.subTest(name=bad_name), self.assertRaisesRegex(ValueError, 'unsafe'):
                cloud.extract_bundle(bad, self.root / 'bad-output')
        with zipfile.ZipFile(self.root / 'link.zip', 'w') as bundle:
            for i in range(6):
                bundle.writestr(str(i), 'fixture')
            link = zipfile.ZipInfo('link')
            link.external_attr = 0o120777 << 16
            bundle.writestr(link, '/tmp/target')
        with self.assertRaisesRegex(ValueError, 'unsafe'):
            cloud.extract_bundle(self.root / 'link.zip', self.root / 'link-output')

    def status(self):
        return dict(id=BUILD, attributes=dict(sourceCommit=dict(commitSha=SOURCE), isPullRequestBuild=False,
                    executionProgress='COMPLETE', completionStatus='SUCCEEDED'),
                    relationships=dict(workflow=dict(data=dict(id=WORKFLOW)), product=dict(data=dict(id=PRODUCT))))

    def test_only_successful_non_pr_cloud_build_from_approved_workflow_is_accepted(self):
        self.assertTrue(cloud.validate_cloud_status(self.status(), self.report, WORKFLOW, PRODUCT))
        for field, value in (('completionStatus', 'FAILED'), ('completionStatus', 'SKIPPED'),
                             ('isPullRequestBuild', True), ('sourceCommit', dict(commitSha='b' * 40))):
            status = self.status()
            status['attributes'][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                cloud.validate_cloud_status(status, self.report, WORKFLOW, PRODUCT)
        status = self.status()
        status['attributes']['executionProgress'] = 'RUNNING'
        self.assertFalse(cloud.validate_cloud_status(status, self.report, WORKFLOW, PRODUCT))
        with self.assertRaises(ValueError):
            cloud.validate_cloud_status(self.status(), self.report, PRODUCT, PRODUCT)

    def test_receiver_waits_for_real_cloud_completion_and_propagates_failure(self):
        pending = self.status()
        pending['attributes']['executionProgress'] = 'RUNNING'
        env = dict(KEYKEY_MACOS_RELEASE_WORKFLOW_ID=WORKFLOW, KEYKEY_MACOS_CLOUD_PRODUCT_ID=PRODUCT)
        with patch.dict(os.environ, env), patch.object(cloud, 'asc_request', side_effect=[dict(data=pending), dict(data=self.status())]), \
                patch.object(cloud.time, 'sleep') as sleep:
            cloud.wait_for_cloud(self.report)
            sleep.assert_called_once_with(10)
        failed = self.status()
        failed['attributes']['completionStatus'] = 'ERRORED'
        with patch.dict(os.environ, env), patch.object(cloud, 'asc_request', return_value=dict(data=failed)), \
                self.assertRaisesRegex(ValueError, 'did not succeed'):
            cloud.wait_for_cloud(self.report)

    def test_failed_cloud_build_never_reaches_release_upload(self):
        def api(endpoint):
            if endpoint.startswith('git/ref/'):
                return dict(object=dict(type='commit', sha=SOURCE))
            if endpoint.startswith('compare/'):
                return dict(status='identical', merge_base_commit=dict(sha=SOURCE))
            raise AssertionError('Release assets were accessed before Cloud completion')
        env = dict(GITHUB_REPOSITORY=cloud.REPOSITORY, GITHUB_REF='refs/heads/master', GITHUB_EVENT_NAME='workflow_dispatch',
                   KEYKEY_MACOS_RELEASE_WORKFLOW_ID=WORKFLOW)
        with patch.dict(os.environ, env), patch.object(cloud, 'api', side_effect=api), \
                patch.object(cloud, 'wait_for_cloud', side_effect=ValueError('Cloud failed')), \
                patch.object(cloud.subprocess, 'run', wraps=subprocess.run) as run, self.assertRaisesRegex(ValueError, 'Cloud failed'):
            cloud.publish(self.directory, 'v1.3.7', BUILD, OPENSSL)
        self.assertFalse(any(call.args[0][:3] == ['gh', 'release', 'upload'] for call in run.call_args_list))

    def test_publisher_refuses_existing_different_bytes_before_any_upload(self):
        def api(endpoint):
            if endpoint.startswith('git/ref/'):
                return dict(object=dict(type='commit', sha=SOURCE))
            if endpoint.startswith('compare/'):
                return dict(status='identical', merge_base_commit=dict(sha=SOURCE))
            return dict(draft=False, prerelease=False, assets=[dict(name=self.files['package'], size=1, digest='sha256:' + '0' * 64)])
        env = dict(GITHUB_REPOSITORY=cloud.REPOSITORY, GITHUB_REF='refs/heads/master', GITHUB_EVENT_NAME='workflow_dispatch',
                   KEYKEY_MACOS_RELEASE_WORKFLOW_ID=WORKFLOW)
        with patch.dict(os.environ, env), patch.object(cloud, 'api', side_effect=api), \
                patch.object(cloud, 'wait_for_cloud'), patch.object(cloud.subprocess, 'run', wraps=subprocess.run) as run, \
                self.assertRaisesRegex(ValueError, 'refusing replacement'):
            cloud.publish(self.directory, 'v1.3.7', BUILD, OPENSSL)
        self.assertFalse(any(call.args[0][:3] == ['gh', 'release', 'upload'] for call in run.call_args_list))

    def test_asc_client_rejects_foreign_pagination_before_sending_token(self):
        with patch.object(cloud, 'asc_token') as token, self.assertRaisesRegex(ValueError, 'Unexpected'):
            cloud.asc_request('https://example.invalid/v1/ciBuildRuns')
        token.assert_not_called()

    def test_cloud_feed_validates_publisher_run_without_confusing_tooling_and_product_commits(self):
        spec = importlib.util.spec_from_file_location('cloud_update_test', ROOT / '.github/scripts/prepare-macos-update.py')
        update = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(update)
        info = dict(run_url=f'https://github.com/{cloud.REPOSITORY}/actions/runs/123', run_attempt='1',
                    tooling_sha='b' * 40, cloud=dict(build_id=BUILD))
        run = dict(id=123, repository=dict(full_name=cloud.REPOSITORY), head_repository=dict(full_name=cloud.REPOSITORY),
                   path=cloud.PUBLISH_WORKFLOW, event='workflow_dispatch', conclusion='success',
                   head_sha='b' * 40, head_branch='master', run_attempt=1)
        with patch.object(update, 'api', return_value=run):
            update.validate_run(info, SOURCE, '123')
        for changes in (dict(conclusion='failure'), dict(head_branch='feature'), dict(head_sha='c' * 40), dict(event='pull_request')):
            with patch.object(update, 'api', return_value=dict(run, **changes)), self.assertRaises(ValueError):
                update.validate_run(info, SOURCE)

    def test_native_signing_is_not_available_in_branch_test_workflow(self):
        with patch.dict(os.environ, dict(CI_WORKFLOW=cloud.TEST_WORKFLOW)), patch.object(cloud.macos_release, 'source_version', return_value='1.3.7'), \
                patch.object(cloud, 'output', return_value=SOURCE), self.assertRaisesRegex(ValueError, 'tagged'):
            cloud.produce(self.root / 'app', self.root / 'formal', OPENSSL)


    def test_publisher_uploads_only_verified_mac_assets_and_records_cloud_and_tools_separately(self):
        stored = {}
        real_run = subprocess.run
        def api(endpoint):
            if endpoint.startswith('git/ref/'):
                return dict(object=dict(type='commit', sha=SOURCE))
            if endpoint.startswith('compare/'):
                return dict(status='identical', merge_base_commit=dict(sha=SOURCE))
            self.assertTrue(endpoint.startswith('releases/tags/'))
            return dict(draft=False, prerelease=False, assets=list(stored.values()))
        def run(args, **kwargs):
            if args[:3] == ['gh', 'release', 'upload']:
                path = Path(args[-1])
                if path.name.endswith('.pkg.zip'):
                    self.assertNotIn('--clobber', args)
                stored[path.name] = dict(name=path.name, size=path.stat().st_size,
                                         digest='sha256:' + cloud.metadata.digest(path))
                return subprocess.CompletedProcess(args, 0)
            return real_run(args, **kwargs)
        env = dict(GITHUB_REPOSITORY=cloud.REPOSITORY, GITHUB_REF='refs/heads/master', GITHUB_EVENT_NAME='workflow_dispatch',
                   KEYKEY_MACOS_RELEASE_WORKFLOW_ID=WORKFLOW, GITHUB_RUN_ID='123', GITHUB_RUN_ATTEMPT='1')
        with patch.dict(os.environ, env), patch.object(cloud, 'api', side_effect=api), \
                patch.object(cloud, 'wait_for_cloud'), patch.object(cloud, 'output', return_value='b' * 40), \
                patch.object(cloud.subprocess, 'run', side_effect=run):
            cloud.publish(self.directory, 'v1.3.7', BUILD, OPENSSL)
        info = json.loads((self.directory / self.files['info']).read_text())
        self.assertEqual(info['source_sha'], SOURCE)
        self.assertEqual(info['tooling_sha'], 'b' * 40)
        self.assertEqual(info['cloud']['build_id'], BUILD)
        self.assertEqual(len(stored), 8)
        self.assertEqual(json.loads((self.directory / 'publication.json').read_text())['release_tag'], 'v1.3.7')

    def test_start_resolves_the_exact_tag_across_pages_and_uses_apple_relationships(self):
        def api(endpoint):
            if endpoint.startswith('git/ref/'):
                return dict(object=dict(type='commit', sha=SOURCE))
            if endpoint.startswith('compare/'):
                return dict(status='identical', merge_base_commit=dict(sha=SOURCE))
            return dict(draft=False, prerelease=False, assets=[])
        responses = [
            dict(data=dict(attributes=dict(isEnabled=True), relationships=dict(
                product=dict(data=dict(id=PRODUCT)), repository=dict(data=dict(id='repository'))))),
            dict(data=dict(attributes=dict(httpCloneUrl='https://github.com/polobread/KeyKey.git'))),
            dict(data=[], links=dict(next='https://api.appstoreconnect.apple.com/v1/references-page-2')),
            dict(data=[dict(id='tag-id', attributes=dict(canonicalName='refs/tags/v1.3.7', kind='TAG', isDeleted=False))]),
            dict(data=[]), dict(data=dict(id=BUILD)),
        ]
        env = dict(GITHUB_REPOSITORY=cloud.REPOSITORY, GITHUB_EVENT_NAME='release',
                   KEYKEY_MACOS_RELEASE_WORKFLOW_ID=WORKFLOW, KEYKEY_MACOS_CLOUD_PRODUCT_ID=PRODUCT)
        with patch.dict(os.environ, env), patch.object(cloud, 'api', side_effect=api), \
                patch.object(cloud, 'asc_request', side_effect=responses) as request:
            cloud.start('v1.3.7')
        endpoint, body = request.call_args.args
        self.assertEqual(endpoint, '/v1/ciBuildRuns')
        self.assertEqual(body['data']['relationships']['sourceBranchOrTag']['data'],
                         dict(type='scmGitReferences', id='tag-id'))

    def test_apple_api_token_interoperates_with_standard_es256_verification(self):
        try:
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import ec
            from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
        except ImportError:
            self.skipTest('cryptography is installed by the Ubuntu Cloud workflows')
        key = ec.generate_private_key(ec.SECP256R1())
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
        with patch.dict(os.environ, dict(APP_STORE_CONNECT_PRIVATE_KEY=pem, APP_STORE_CONNECT_KEY_ID='key-id',
                                       APP_STORE_CONNECT_ISSUER_ID='issuer')), patch.object(cloud.time, 'time', return_value=10000):
            token = cloud.asc_token()
        header, payload, signature = token.split('.')
        decode = lambda value: base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))
        raw = decode(signature)
        der = encode_dss_signature(int.from_bytes(raw[:32], 'big'), int.from_bytes(raw[32:], 'big'))
        key.public_key().verify(der, (header + '.' + payload).encode(), ec.ECDSA(hashes.SHA256()))
        self.assertEqual(json.loads(decode(header))['alg'], 'ES256')
        claims = json.loads(decode(payload))
        self.assertEqual(claims['aud'], 'appstoreconnect-v1')
        self.assertLessEqual(claims['exp'] - claims['iat'], 1200)


    def test_notification_outage_preserves_successful_cloud_build_for_manual_handoff(self):
        with patch.dict(os.environ, dict(KEYKEY_MACOS_GITHUB_ACTIONS_TOKEN='isolated-token')), \
                patch.object(cloud, 'put_private') as upload, patch.object(cloud, 'urlopen', side_effect=OSError('offline')):
            cloud.upload_and_notify(self.report, self.root / 'bundle.zip')
        upload.assert_called_once()

    def test_private_upload_failure_prevents_publication_notification(self):
        with patch.object(cloud, 'put_private', side_effect=ValueError('upload failed')), \
                patch.object(cloud, 'urlopen') as notify, self.assertRaisesRegex(ValueError, 'upload failed'):
            cloud.upload_and_notify(self.report, self.root / 'bundle.zip')
        notify.assert_not_called()

    def test_beta_candidate_uses_its_own_native_attestation_without_promoting_stable(self):
        package = self.directory / self.files['package']
        beta = cloud.release_entry(package, '1.3.7-beta1', 'v1.3.7-beta1', SOURCE, '15.0.0')
        with self.assertRaises(ValueError):
            cloud.metadata.verify_attestation(beta, self.directory, self.public, OPENSSL)
        with patch.object(cloud.metadata, 'verify_platform_package'):
            cloud.metadata.attest(dict(schema_version=1, channel='beta', releases=[beta]), self.key,
                                  self.root / 'beta-attest', self.public, OPENSSL)
        result = cloud.metadata.build(dict(schema_version=1, channel='beta', releases=[beta]), self.key,
                                      'https://example.invalid/releases', self.root / 'beta-candidate',
                                      self.public, OPENSSL, self.root / 'beta-attest')
        self.assertEqual(result['channel'], 'beta')
        self.assertEqual(result['releases'][0]['release_tag'], 'v1.3.7-beta1')


    def test_disposable_signing_keychain_restores_cloud_search_list_on_failure(self):
        env = dict(APPLE_DEVELOPER_ID_P12=base64.b64encode(b'isolated-p12').decode(),
                   APPLE_DEVELOPER_ID_P12_PASSWORD='isolated-password', APPLE_ID='test@example.invalid',
                   APPLE_TEAM_ID='ABCDE12345', APPLE_APP_SPECIFIC_PASSWORD='isolated-app-password')
        commands = []
        def run(args, **kwargs):
            commands.append(args)
            # Simulate an import failure after the temporary keychain was created.
            return subprocess.CompletedProcess(args, 1 if args[:2] == ('security', 'import') else 0)
        with patch.dict(os.environ, env), patch.object(cloud, 'output', return_value='"/tmp/original.keychain-db"'), \
                patch.object(cloud.subprocess, 'run', side_effect=run), self.assertRaisesRegex(ValueError, 'credential setup failed'):
            with cloud.signing_environment(self.root):
                self.fail('Failed credential import reached signing')
        self.assertFalse((self.root / 'certificates.p12').exists())
        self.assertIn(['security', 'list-keychains', '-d', 'user', '-s', '/tmp/original.keychain-db'], commands)
        self.assertIn(['security', 'delete-keychain', str(self.root / 'signing.keychain-db')], commands)


    def test_formal_cloud_signing_stops_before_network_if_tracked_source_changed(self):
        env = dict(CI_WORKFLOW=cloud.RELEASE_WORKFLOW, CI_TAG='v1.3.7', CI_COMMIT=SOURCE, CI_PULL_REQUEST_NUMBER='')
        with patch.dict(os.environ, env), patch.object(cloud.macos_release, 'source_version', return_value='1.3.7'), \
                patch.object(cloud, 'output', return_value=SOURCE), \
                patch.object(cloud.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1)), \
                patch.object(cloud, 'urlopen') as request, self.assertRaisesRegex(ValueError, 'Tracked release source'):
            cloud.source_context()
        request.assert_not_called()


    def test_ubuntu_feed_signing_consumes_cloud_proof_without_native_tools(self):
        spec = importlib.util.spec_from_file_location('portable_cloud_update', ROOT / '.github/scripts/prepare-macos-update.py')
        update = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(update)
        checkout = self.root / 'checkout'
        (checkout / 'update').mkdir(parents=True)
        (checkout / 'update/config.json').write_text(json.dumps(dict(
            public_ed25519_key=self.public, macos_feed_url='https://example.invalid/keykey/update/stable/macos-arm64.xml')))
        prepared = self.root / 'prepared'
        shutil.copytree(self.directory, prepared / 'original')
        package = prepared / 'original' / self.files['package']
        cloud.write_json(prepared / 'plan.json', dict(file=str(package), version='1.3.7', release_tag='v1.3.7',
                         source_sha=SOURCE, sha256=cloud.metadata.digest(package), size=package.stat().st_size,
                         base_sha=SOURCE, move_to_cdn=False, cloud_build_id=BUILD))
        snapshot = [('metadata.json', json.dumps(dict(schema_version=1, channel='stable', releases=[])).encode()),
                    ('metadata.json.sig', b'baseline fixture')]
        real_run = subprocess.run
        def run(args, **kwargs):
            if args[:2] == ['git', 'ls-files']:
                return subprocess.CompletedProcess(args, 1)
            return real_run(args, **kwargs)
        env = dict(KEYKEY_MACOS_RELEASE_WORKFLOW_ID=WORKFLOW, RELEASE_MIRROR_BASE_URL='https://example.invalid')
        with patch.dict(os.environ, env), patch.object(update, 'ROOT', checkout), \
                patch.object(update, 'output', return_value=SOURCE), patch.object(update.feeds, 'channel_snapshot', return_value=snapshot), \
                patch.object(cloud.subprocess, 'run', side_effect=run), \
                patch.object(update, 'package_info', side_effect=AssertionError('Native payload tools on Ubuntu')), \
                patch.object(cloud.metadata, 'verify_platform_package', side_effect=AssertionError('Native package tools on Ubuntu')):
            update.sign_candidate(prepared, self.key, OPENSSL)
        proposal = prepared / 'proposal/metadata.json'
        cloud.metadata.verify(proposal, proposal.with_suffix('.json.sig').read_text().strip(), self.public, OPENSSL)
        entry = json.loads(proposal.read_text())['releases'][0]
        self.assertEqual(entry['source_sha'], SOURCE)
        self.assertEqual(entry['sha256'], cloud.metadata.digest(package))


class CloudHookTests(unittest.TestCase):
    """Run the real shell entry points with isolated tools and repository files."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.scripts = self.root / 'Source/ci_scripts'
        self.scripts.mkdir(parents=True)
        for name in ('ci_post_clone.sh', 'ci_post_xcodebuild.sh', 'ios-post-clone.sh',
                     'macos-upload-test-package.sh'):
            shutil.copy2(ROOT / 'Source/ci_scripts' / name, self.scripts / name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.log = self.root / 'commands.jsonl'
        self.env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ['PATH'],
                        CI_PRODUCT_PLATFORM='iOS', CI_WORKFLOW='Default', CI_BRANCH='master',
                        CI_XCODEBUILD_ACTION='archive', CI_BUILD_NUMBER='42',
                        CI_PRIMARY_REPOSITORY_PATH=str(self.root), HOOK_TEST_ROOT=str(self.root),
                        HOOK_COMMAND_LOG=str(self.log))
        self.env.pop('KEYKEY_MACOS_UPLOAD_URL', None)
        for name in ('HOOK_FAIL', 'HOOK_EXIT', 'HOOK_CURL_EXIT'):
            self.env.pop(name, None)
        core = self.root / 'Source/Guanyinma'
        core.mkdir()
        (core / 'rust-toolchain.toml').write_text('[toolchain]\nchannel = "1.96.0"\n')
        database = self.root / 'Source/Distributions/Takao/CookedDatabase/KeyKey.db'
        database.parent.mkdir(parents=True)
        database.write_bytes(b'isolated database fixture')
        (self.root / 'Source/Loaders/iOS-Keyboard').mkdir(parents=True)
        tool = r"""import json, os
from pathlib import Path
import sys
name = Path(sys.argv[0]).name
args = sys.argv[1:]
with open(os.environ['HOOK_COMMAND_LOG'], 'a') as log:
    log.write(json.dumps(dict(tool=name, args=args, cwd=os.getcwd())) + '\n')
if os.environ.get('HOOK_FAIL') == name or (os.environ.get('HOOK_FAIL') == 'smoke' and '--smoke' in args):
    raise SystemExit(7)
if name == 'rustup' and '--smoke' in args:
    report = Path(os.environ['HOOK_TEST_ROOT']) / 'artifacts/guanyinma-core/xcode-cloud-ios'
    report.mkdir(parents=True, exist_ok=True)
    (report / 'report.json').write_text(json.dumps(dict(target='aarch64-apple-ios-sim', c_abi=dict(checks=63))))
    (report / 'simulator.json').write_text(json.dumps(dict(runtime='isolated simulator')))
if name == 'python3' and ('-c' in args or '-' in args):
    os.execv(sys.executable, [sys.executable, *args])
raise SystemExit(int(os.environ.get('HOOK_EXIT', '0')))
"""
        for name in ('rustup', 'xcrun', 'python3'):
            self.tool(self.bin / name, tool)
        for name in ('macos-post-clone.sh', 'macos-post-xcodebuild.sh'):
            self.tool(self.scripts / name, tool)

    def tool(self, path, code):
        path.write_text('#!' + sys.executable + '\n' + code)
        path.chmod(0o755)

    def run_hook(self, name, **env):
        return subprocess.run([str(self.scripts / name)], cwd=self.root, env=dict(self.env, **env),
                              text=True, capture_output=True)

    def commands(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_repository_has_one_cloud_hook_directory(self):
        directories = {path.parent for path in (ROOT / 'Source').rglob('ci_post_clone.sh')
                       if path.parent.name == 'ci_scripts'}
        self.assertEqual(directories, {ROOT / 'Source/ci_scripts'})

    def test_ios_default_archive_keeps_prerequisites_build_number_smoke_and_cleanup(self):
        # Also exercise the helper's new location without a Cloud root override.
        self.env.pop('CI_PRIMARY_REPOSITORY_PATH')
        result = self.run_hook('ci_post_clone.sh')
        self.assertEqual(result.returncode, 0, result.stderr)
        commands = self.commands()
        rustup = [row['args'] for row in commands if row['tool'] == 'rustup']
        self.assertEqual(rustup[0], ['toolchain', 'install', '1.96.0', '--profile', 'minimal', '--component', 'rust-src'])
        self.assertEqual(rustup[1], ['target', 'add', '--toolchain', '1.96.0',
                                   'aarch64-apple-ios', 'aarch64-apple-ios-sim', 'x86_64-apple-ios'])
        verifier = str(self.root / 'Source/Distributions/Takao/DatabaseCooker/verify-smart-mandarin-db.py')
        self.assertTrue(any(row['tool'] == 'python3' and row['args'][0] == verifier for row in commands))
        agvtool = next(row for row in commands if row['tool'] == 'xcrun')
        self.assertEqual(agvtool['args'], ['agvtool', 'new-version', '-all', '42'])
        self.assertEqual(agvtool['cwd'], str(self.root / 'Source/Loaders/iOS-Keyboard'))
        smoke = [args for args in rustup if '--smoke' in args]
        self.assertEqual(len(smoke), 1)
        self.assertIn('--platform', smoke[0])
        self.assertIn('ios', smoke[0])
        self.assertTrue(any('cleanup-ios' in row['args'] for row in commands))
        self.assertFalse(any(row['tool'].startswith('macos-') for row in commands))

    def test_ios_smoke_keeps_existing_workflow_branch_and_action_conditions(self):
        for changes in (dict(CI_BRANCH='feature'), dict(CI_WORKFLOW='Another iOS workflow'),
                        dict(CI_XCODEBUILD_ACTION='build')):
            with self.subTest(changes=changes):
                self.log.unlink(missing_ok=True)
                result = self.run_hook('ci_post_clone.sh', **changes)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(any(row['tool'] == 'xcrun' for row in self.commands()))
                self.assertFalse(any('--smoke' in row['args'] or 'cleanup-ios' in row['args']
                                     for row in self.commands()))
        self.log.unlink()
        result = self.run_hook('ci_post_xcodebuild.sh')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.commands(), [])

    def test_ios_failures_propagate_and_smoke_failure_still_cleans_up(self):
        for failure in ('rustup', 'smoke'):
            with self.subTest(failure=failure):
                self.log.unlink(missing_ok=True)
                result = self.run_hook('ci_post_clone.sh', HOOK_FAIL=failure)
                self.assertEqual(result.returncode, 7, result.stderr)
                self.assertEqual(any('cleanup-ios' in row['args'] for row in self.commands()), failure == 'smoke')
        self.log.unlink()
        result = self.run_hook('ci_post_clone.sh', CI_BUILD_NUMBER='42-invalid')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(any(row['tool'] == 'xcrun' for row in self.commands()))

    def test_macos_workflows_route_to_their_helpers_and_preserve_failure(self):
        for workflow in (cloud.TEST_WORKFLOW, cloud.RELEASE_WORKFLOW):
            for hook, helper in (('ci_post_clone.sh', 'macos-post-clone.sh'),
                                 ('ci_post_xcodebuild.sh', 'macos-post-xcodebuild.sh')):
                with self.subTest(workflow=workflow, hook=hook):
                    self.log.unlink(missing_ok=True)
                    result = self.run_hook(hook, CI_PRODUCT_PLATFORM='macOS', CI_WORKFLOW=workflow, HOOK_EXIT='7')
                    self.assertEqual(result.returncode, 7, result.stderr)
                    self.assertEqual([row['tool'] for row in self.commands()], [helper])
        for hook in ('ci_post_clone.sh', 'ci_post_xcodebuild.sh'):
            result = self.run_hook(hook, CI_PRODUCT_PLATFORM='')
            self.assertNotEqual(result.returncode, 0)

    def upload(self, url=None, status=0):
        self.log.unlink(missing_ok=True)
        package = self.root / 'keykey-macos-cloud-artifacts.zip'
        package.write_bytes(b'isolated unsigned bundle')
        self.tool(self.bin / 'curl', r"""import json, os, sys
with open(os.environ['HOOK_COMMAND_LOG'], 'a') as log:
    log.write(json.dumps(dict(tool='curl', args=sys.argv[1:], config=sys.stdin.read())) + '\n')
raise SystemExit(int(os.environ['HOOK_CURL_EXIT']))
""")
        env = dict(self.env, HOOK_CURL_EXIT=str(status))
        if url is not None:
            env['KEYKEY_MACOS_UPLOAD_URL'] = url
        return subprocess.run([str(self.scripts / 'macos-upload-test-package.sh'), str(package)],
                              cwd=self.root, env=env, text=True, capture_output=True)

    def test_unsigned_package_needs_no_upload_url(self):
        result = self.upload()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('No test-package upload URL', result.stdout)
        self.assertEqual(self.commands(), [])

    def test_optional_upload_success_and_expired_url_do_not_change_build_result(self):
        url = 'https://isolated.s3.ap-east-2.amazonaws.com/test.zip?X-Amz-Signature=isolated-signature'
        for status in (0, 22):
            with self.subTest(status=status):
                result = self.upload(url, status)
                self.assertEqual(result.returncode, 0, result.stderr)
                command = next(row for row in self.commands() if row['tool'] == 'curl')
                self.assertNotIn(url, command['args'])
                self.assertEqual(command['config'], 'url = "' + url + '"\n')
                self.assertIn(str(self.root / 'keykey-macos-cloud-artifacts.zip'), command['args'])
                self.assertNotIn('isolated-signature', result.stdout + result.stderr)
                if status:
                    self.assertIn('Optional unsigned test-package upload failed', result.stderr)
                else:
                    self.assertIn('Uploaded the unsigned macOS package', result.stdout)

    def test_invalid_optional_upload_url_is_not_sent_to_curl(self):
        result = self.upload('https://example.invalid/?X-Amz-Signature=isolated-signature')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Optional unsigned test-package upload failed', result.stderr)
        self.assertEqual(next(row for row in self.commands() if row['tool'] == 'curl')['config'], '')


if __name__ == '__main__':
    unittest.main()
