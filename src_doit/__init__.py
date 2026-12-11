from .pymodules import *  # NOQA

from pathlib import Path
import sys

from hat import asn1
from hat import json
from hat import sbs
from hat.doit.c import get_task_clang_format
from hat.doit.docs import (build_sphinx,
                           build_pdoc)
from hat.doit.js import (get_task_build_npm,
                         ESLintConf,
                         run_eslint)
from hat.doit.py import (get_task_build_wheel,
                         get_task_run_pytest,
                         run_flake8,
                         get_py_versions)

from . import common
from . import pymodules


__all__ = ['task_clean_all',
           'task_build',
           'task_build_py',
           'task_build_js',
           'task_build_ts',
           'task_check',
           'task_test',
           'task_docs',
           'task_asn1',
           'task_json_schema',
           'task_sbs',
           'task_peru',
           'task_format',
           'task_node_modules',
           *pymodules.__all__]


build_docs_dir = common.build_dir / 'docs'
build_py_dir = common.build_dir / 'py'
build_js_dir = common.build_dir / 'js'
build_ts_dir = common.build_dir / 'ts'


def task_clean_all():
    """Clean all"""
    return {'actions': [(common.rm_rf, [
        common.build_dir,
        *common.src_py_dir.rglob('asn1_repo.json'),
        *common.src_py_dir.rglob('json_schema_repo.json'),
        *common.src_py_dir.rglob('sbs_repo.json'),
        *(common.src_py_dir / 'hat/drivers/serial').glob('_native_serial.*'),
        *(common.src_py_dir /
          'hat/drivers/modbus/transport').glob('_encoder.*')])]}


def task_build():
    """Build"""
    return {'actions': None,
            'task_dep': ['build_py',
                         'build_js']}


def task_build_py():
    """Build Python wheel"""
    return get_task_build_wheel(
        src_dir=common.src_py_dir,
        build_dir=build_py_dir,
        py_versions=get_py_versions(common.py_limited_api),
        py_limited_api=common.py_limited_api,
        platform=common.target_platform,
        is_purelib=False,
        task_dep=['asn1',
                  'json_schema',
                  'sbs',
                  'pymodules'])


def task_build_js():
    """Build JavaScript npm"""
    exports = {'./juggler': {'types': './juggler.d.ts',
                             'default': './juggler.js'}}

    return get_task_build_npm(src_dir=build_ts_dir,
                              build_dir=build_js_dir,
                              name='@hat-open/drivers',
                              main=None,
                              exports=exports,
                              task_dep=['build_ts',
                                        'node_modules'])


def task_build_ts():
    """Build TypeScript"""
    return {'actions': ['npx tsc'],
            'task_dep': ['node_modules']}


def task_check():
    """Check with flake8"""
    return {'actions': [(run_flake8, [common.src_py_dir]),
                        (run_flake8, [common.pytest_dir]),
                        (run_eslint, [common.src_js_dir, ESLintConf.TS])],
            'task_dep': ['node_modules']}


def task_test():
    """Test"""
    return get_task_run_pytest(task_dep=['asn1',
                                         'json_schema',
                                         'sbs',
                                         'pymodules'])


def task_docs():
    """Docs"""

    def build():
        build_sphinx(src_dir=common.docs_dir,
                     dst_dir=build_docs_dir,
                     project='hat-drivers')
        build_pdoc(module='hat.drivers',
                   dst_dir=build_docs_dir / 'py_api')

    return {'actions': [build],
            'task_dep': ['asn1',
                         'sbs',
                         'pymodules']}


def task_asn1():
    """Generate ASN.1 repository"""
    yield _get_subtask_asn1(
        src_paths=[common.schemas_asn1_dir / 'acse.asn'],
        dst_path=common.src_py_dir / 'hat/drivers/acse/asn1_repo.json')

    yield _get_subtask_asn1(
        src_paths=[common.schemas_asn1_dir / 'copp.asn'],
        dst_path=common.src_py_dir / 'hat/drivers/copp/asn1_repo.json')

    yield _get_subtask_asn1(
        src_paths=[common.schemas_asn1_dir / 'mms.asn'],
        dst_path=common.src_py_dir / 'hat/drivers/mms/asn1_repo.json')

    yield _get_subtask_asn1(
        src_paths=list((common.schemas_asn1_dir / 'snmp').rglob('*.asn')),
        dst_path=common.src_py_dir / 'hat/drivers/snmp/encoder/asn1_repo.json')


def task_json_schema():
    """Generate JSON Schema repository"""
    yield _get_subtask_json_schema(
        src_paths=[common.schemas_json_dir / 'iec61850/readout.yaml'],
        dst_path=(common.src_py_dir /
                  'hat/drivers/iec61850/manager/json_schema_repo.json'))


def task_sbs():
    """Generate SBS repository"""
    yield _get_subtask_sbs(
        src_paths=[common.schemas_sbs_dir / 'chatter.sbs'],
        dst_path=common.src_py_dir / 'hat/drivers/chatter/sbs_repo.json')


def task_peru():
    """Peru"""
    return {'actions': [f'{sys.executable} -m peru sync']}


def task_format():
    """Format"""
    yield from get_task_clang_format([*Path('src_c').rglob('*.c'),
                                      *Path('src_c').rglob('*.h')])


def task_node_modules():
    """Install node_modules"""
    return {'actions': ['npm install --silent --progress false']}


def _get_subtask_asn1(src_paths, dst_path):

    def generate():
        repo = asn1.create_repository(*src_paths)
        data = asn1.repository_to_json(repo)
        json.encode_file(data, dst_path, indent=None)

    return {'name': str(dst_path),
            'actions': [generate],
            'file_dep': src_paths,
            'targets': [dst_path]}


def _get_subtask_json_schema(src_paths, dst_path):

    def generate():
        repo = json.create_schema_repository(*src_paths)
        json.encode_file(repo, dst_path, indent=None)

    return {'name': str(dst_path),
            'actions': [generate],
            'file_dep': src_paths,
            'targets': [dst_path]}


def _get_subtask_sbs(src_paths, dst_path):

    def generate():
        repo = sbs.Repository(*src_paths)
        data = repo.to_json()
        json.encode_file(data, dst_path, indent=None)

    return {'name': str(dst_path),
            'actions': [generate],
            'file_dep': src_paths,
            'targets': [dst_path]}
