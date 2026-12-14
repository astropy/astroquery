# Licensed under a 3-clause BSD style license - see LICENSE.rst
"""
===============
Euclid TAP plus
===============
European Space Astronomy Centre (ESAC)
European Space Agency (ESA)
"""
import glob
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import astropy.units as u
import numpy as np
import pytest
from astropy import coordinates
from astropy.coordinates.sky_coordinate import SkyCoord
from astropy.io.votable import parse_single_table
from astropy.table import Column, Table
from astropy.units import Quantity
from astropy.utils.data import get_pkg_data_filename
from requests import HTTPError

from astroquery.esa.euclid.core import EuclidClass
from astroquery.esa.euclid.core import conf
from astroquery.utils.commons import ASTROPY_LT_7_1_1
from astroquery.utils.tap.conn.tests.DummyConnHandler import DummyConnHandler
from astroquery.utils.tap.conn.tests.DummyResponse import DummyResponse
from astroquery.utils.tap.core import TapPlus, Tap
from astroquery.utils.tap.model.tapcolumn import TapColumn
from astroquery.utils.tap.model.taptable import TapTableMeta

package = "astroquery.esa.euclid.tests"

JOB_DATA_FILE_NAME = get_pkg_data_filename(os.path.join("data", 'job_1.vot'), package=package)
JOB_DATA = Path(JOB_DATA_FILE_NAME).read_text()

JOB_ASYNC_FILE_NAME = get_pkg_data_filename(os.path.join("data", 'jobs.xml'), package=package)
JOBS_ASYNC_DATA = Path(JOB_ASYNC_FILE_NAME).read_text()

TABLE_FILE_NAME = get_pkg_data_filename(os.path.join("data", '1714556098855O-result.vot'), package=package)
TABLE_DATA = Path(TABLE_FILE_NAME).read_text()

TABLE_SIA_FILE_NAME = get_pkg_data_filename(os.path.join("data", 'sia_test.vot'), package=package)

RADIUS = 1 * u.deg
SKYCOORD = SkyCoord(ra=19 * u.deg, dec=20 * u.deg, frame="icrs")

PRODUCT_LIST_FILE_NAME = get_pkg_data_filename(os.path.join("data", 'test_get_product_list.vot'), package=package)
TEST_GET_PRODUCT_LIST = Path(PRODUCT_LIST_FILE_NAME).read_text()

LE3_SCIENTIFIC_PRODUCT_LIST_FILE_NAME = get_pkg_data_filename(
    os.path.join("data", 'test_get_scientific_product_list.csv'), package=package)
TEST_GET_SCIENTIFIC_PRODUCT_LIST = Path(LE3_SCIENTIFIC_PRODUCT_LIST_FILE_NAME).read_text()

LE3_VALID_CONFIGURATION_FILE_NAME = get_pkg_data_filename(
    os.path.join("data", 'test_get_valid_le3_configuration.vot'), package=package)
TEST_GET_LE3_VALID_CONFIGURATION = Path(LE3_VALID_CONFIGURATION_FILE_NAME).read_text()

MULTIPLE_GET_SPECTRUM = get_pkg_data_filename(os.path.join("data", 'get_spectrum_output.zip'), package=package)

SINGLE_GET_SPECTRUM = get_pkg_data_filename(os.path.join("data", '1499442653027920313.fits.zip'), package=package)


def make_table_metadata(table_name, ra, dec):
    tap_table = TapTableMeta()
    tap_table.name = table_name
    tap_column_ra = TapColumn(0)
    tap_column_ra.name = ra
    tap_table.add_column(tap_column_ra)
    tap_column_dec = TapColumn(0)
    tap_column_dec.name = dec
    tap_table.add_column(tap_column_dec)
    return tap_table


def data_path(filename):
    data_dir = os.path.join(os.path.dirname(__file__), 'data')
    return os.path.join(data_dir, filename)


@pytest.fixture(autouse=True)
def run_before_and_after_tests():
    yield
    remove_temp_dir()


@pytest.fixture
def cross_match_basic_kwargs():
    return {"table_a_full_qualified_name": "schemaA.tableA",
            "table_a_column_ra": "ra",
            "table_a_column_dec": "dec",
            "table_b_full_qualified_name": "catalogue.mer_catalogue",
            "table_b_column_ra": "right_ascension",
            "table_b_column_dec": "declination"}


@pytest.fixture
def cross_match_basic_2_kwargs():
    return {"table_a_full_qualified_name": "user_hola.tableA",
            "table_a_column_ra": "ra",
            "table_a_column_dec": "dec",
            "table_b_full_qualified_name": "catalogue.mer_catalogue",
            "table_b_column_ra": "right_ascension",
            "table_b_column_dec": "declination"}


@pytest.fixture(scope="module")
def mock_querier():
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)

    launch_response = DummyResponse(200)
    launch_response.set_data(method="POST", body=JOB_DATA)
    # The query contains decimals: default response is more robust.
    conn_handler.set_default_response(launch_response)

    return EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)


@pytest.fixture(scope="module")
def mock_querier_async():
    conn_handler = DummyConnHandler()
    tapplus = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)
    cutout_handler = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)
    sia_handler = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)

    jobid = "12345"

    launch_response = DummyResponse(303)
    launch_response_headers = [["location", "http://test:1111/tap/async/" + jobid]]
    launch_response.set_data(method="POST", headers=launch_response_headers)
    conn_handler.set_default_response(launch_response)

    phase_response = DummyResponse(200)
    phase_response.set_data(method="GET", body="COMPLETED")
    conn_handler.set_response("async/" + jobid + "/phase", phase_response)

    results_response = DummyResponse(200)
    results_response.set_data(method="GET", body=JOB_DATA)
    conn_handler.set_response("async/" + jobid + "/results/result", results_response)

    phase_response = DummyResponse(200)
    phase_response.set_data(method="GET", body=JOBS_ASYNC_DATA)
    conn_handler.set_response("async/1479386030738O", phase_response)

    phase_response = DummyResponse(200)
    phase_response.set_data(method="GET", body="COMPLETED")
    conn_handler.set_response("async/1479386030738O/phase", phase_response)

    results_response = DummyResponse(200)
    results_response.set_data(method="GET", body=JOB_DATA)
    conn_handler.set_response("async/1479386030738O/results/result", results_response)

    return EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tapplus, cutout_handler=cutout_handler,
                       sia_handler=sia_handler, show_server_messages=False)


@pytest.fixture(scope="module")
def column_attrs():
    dtypes = {
        "alpha": np.float64,
        "delta": np.float64,
        "source_id": object,
        "table1_oid": np.int32
    }
    columns = {k: Column(name=k, description=k, dtype=v) for k, v in dtypes.items()}

    if ASTROPY_LT_7_1_1:
        columns["source_id"].meta = {"_votable_string_dtype": "char"}
    else:
        columns["source_id"].meta = {"_votable_string_dtype": "char", "_votable_arraysize": "*"}
    return columns


def test_load_environments():
    tap = EuclidClass(environment='PDR')

    assert tap is not None

    tap = EuclidClass(environment='IDR')

    assert tap is not None

    tap = EuclidClass(environment='OTF')

    assert tap is not None

    tap = EuclidClass(environment='REG')

    assert tap is not None

    environment = 'WRONG'
    try:
        EuclidClass(environment='WRONG')
    except Exception as e:
        assert str(e).startswith(f"Invalid environment {environment}. Valid values: {list(conf.ENVIRONMENTS.keys())}")


def test_query_async_object(column_attrs, mock_querier_async):
    coord = SkyCoord(ra=60.3372780005097, dec=-49.93184727724773, unit=(u.deg, u.deg), frame='icrs')
    table = mock_querier_async.query_object(coordinate=coord, width=u.Quantity(0.1, u.deg),
                                            height=u.Quantity(0.1, u.deg), async_job=True)

    assert table is not None

    assert len(table) == 3
    for colname, attrs in column_attrs.items():
        assert table[colname].attrs_equal(attrs)


def test_query_async_object_columns(column_attrs, mock_querier_async):
    coord = SkyCoord(ra=60.3372780005097, dec=-49.93184727724773, unit=(u.deg, u.deg), frame='icrs')
    table = mock_querier_async.query_object(coordinate=coord, width=u.Quantity(0.1, u.deg),
                                            height=u.Quantity(0.1, u.deg), columns=("alpha",), async_job=True)

    assert table is not None

    assert len(table) == 3

    assert table["alpha"].attrs_equal(column_attrs["alpha"])


def test_query_object(column_attrs, mock_querier):
    coord = SkyCoord(ra=60.3372780005097, dec=-49.93184727724773, unit=(u.deg, u.deg), frame='icrs')
    table = mock_querier.query_object(coordinate=coord, width=u.Quantity(0.1, u.deg),
                                      height=u.Quantity(0.1, u.deg))

    assert table is not None

    assert len(table) == 3
    for colname, attrs in column_attrs.items():
        assert table[colname].attrs_equal(attrs)


def test_query_object_columns(column_attrs, mock_querier):
    coord = SkyCoord(ra=60.3372780005097, dec=-49.93184727724773, unit=(u.deg, u.deg), frame='icrs')
    table = mock_querier.query_object(coordinate=coord, width=u.Quantity(0.1, u.deg),
                                      height=u.Quantity(0.1, u.deg), columns=("alpha",))

    assert table is not None

    assert len(table) == 3
    assert table["alpha"].attrs_equal(column_attrs["alpha"])


def test_query_object_async_radius(column_attrs, mock_querier_async):
    coord = SkyCoord(ra=60.3372780005097, dec=-49.93184727724773, unit=(u.deg, u.deg), frame='icrs')
    table = mock_querier_async.query_object(coordinate=coord, radius=RADIUS, async_job=True)

    assert table is not None

    assert len(table) == 3
    for colname, attrs in column_attrs.items():
        assert table[colname].attrs_equal(attrs)


def test_query_object_radius(column_attrs, mock_querier):
    coord = SkyCoord(ra=60.3372780005097, dec=-49.93184727724773, unit=(u.deg, u.deg), frame='icrs')
    table = mock_querier.query_object(coordinate=coord, radius=RADIUS)

    assert table is not None

    assert len(table) == 3
    for colname, attrs in column_attrs.items():
        assert table[colname].attrs_equal(attrs)


def test_query_object_async_radius_columns(column_attrs, mock_querier_async):
    coord = SkyCoord(ra=60.3372780005097, dec=-49.93184727724773, unit=(u.deg, u.deg), frame='icrs')
    table = mock_querier_async.query_object(coordinate=coord, radius=RADIUS, columns=("alpha",), async_job=True)

    assert table is not None

    assert len(table) == 3
    assert table["alpha"].attrs_equal(column_attrs["alpha"])


def test_query_object_radius_columns(column_attrs, mock_querier):
    coord = SkyCoord(ra=60.3372780005097, dec=-49.93184727724773, unit=(u.deg, u.deg), frame='icrs')
    table = mock_querier.query_object(coordinate=coord, radius=RADIUS, columns=("alpha",))

    assert table is not None

    assert len(table) == 3
    assert table["alpha"].attrs_equal(column_attrs["alpha"])


def test_load_tables():
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='GET', context=None, body=TABLE_DATA, headers=None)

    conn_handler.set_response("tables", responseLaunchJob)
    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    table = tap.load_tables()

    assert table is not None

    conn_handler.set_response('tables?only_tables=true&share_accessible=true', responseLaunchJob)
    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    table = tap.load_tables(only_names=True, include_shared_tables=True, verbose=True)

    assert table is not None


def test_load_table():
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='GET', context=None, body=TABLE_DATA, headers=None)

    table = 'schema.my_table'
    conn_handler.set_response(f"tables?tables={table}", responseLaunchJob)
    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    table = tap.load_table(table)

    assert table is not None


def test_launch_sync_job(tmp_path_factory):
    query = "select alpha, delta, source_id, table1_oid from caca"

    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)

    launch_response = DummyResponse(200)
    launch_response.set_data(method="POST", body=JOB_DATA)
    conn_handler.set_default_response(launch_response)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    job = tap.launch_job(query, output_format="votable")

    assert job is not None
    assert job.async_ is False
    assert job.get_phase() == "COMPLETED"
    assert job.failed is False
    assert job.use_names_over_ids is True

    # results
    results = job.get_results()

    assert type(results) is Table
    assert 3 == len(results), len(results)

    # test with parameters
    d = tmp_path_factory.mktemp("data") / 'job_1.vot'
    d.write_text(JOB_DATA, encoding="utf-8")

    name = 'name'
    output_file = str(d)
    output_format = 'votable'
    verbose = True
    dump_to_file = True

    job = tap.launch_job(query,
                         name=name,
                         output_file=output_file,
                         output_format=output_format,
                         verbose=verbose,
                         dump_to_file=dump_to_file)

    assert job is not None
    assert job.async_ is False
    assert job.get_phase() == "COMPLETED"
    assert job.failed is False
    assert job.use_names_over_ids is True

    # results
    results = job.get_results()

    assert type(results) is Table
    assert 3 == len(results), len(results)


@patch.object(TapPlus, 'launch_job')
def test_launch_sync_job_exception(mock_launch_job, caplog):
    query = "select alpha, delta, source_id, table1_oid from caca"

    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)

    launch_response = DummyResponse(200)
    launch_response.set_data(method="POST", body=JOB_DATA)
    conn_handler.set_default_response(launch_response)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    mock_launch_job.side_effect = HTTPError("launch_job HTTPError")

    tap.launch_job(query, output_format="votable")

    mssg = "Query failed: select alpha, delta, source_id, table1_oid from caca: HTTP error: launch_job HTTPError"
    assert caplog.records[0].msg == mssg

    mock_launch_job.side_effect = Exception("launch_job Exception")

    tap.launch_job(query, output_format="votable")

    mssg = "Query failed: select alpha, delta, source_id, table1_oid from caca, launch_job Exception"
    assert caplog.records[1].msg == mssg


def test_launch_async_job():
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)
    jobid = '12345'

    # Launch response
    responseLaunchJob = DummyResponse(303)
    # list of list (httplib implementation for headers in response)
    launchResponseHeaders = [['location', 'http://test:1111/tap/async/' + jobid]]
    responseLaunchJob.set_data(method='POST', headers=launchResponseHeaders)
    conn_handler.set_default_response(responseLaunchJob)

    # Phase response
    responsePhase = DummyResponse(200)
    responsePhase.set_data(method='GET', body="COMPLETED")
    req = "async/" + jobid + "/phase"
    conn_handler.set_response(req, responsePhase)

    # Results response
    responseResultsJob = DummyResponse(200)
    responseResultsJob.set_data(method='GET', body=JOB_DATA)
    req = "async/" + jobid + "/results/result"
    conn_handler.set_response(req, responseResultsJob)

    query = "select alpha, delta, source_id, table1_oid from caca"

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    job = tap.launch_job_async(query, output_format="votable")

    assert job is not None
    assert job.async_ is True
    assert job.get_phase() == "COMPLETED"
    assert job.failed is False
    assert job.use_names_over_ids is True

    # results
    results = job.get_results()

    assert type(results) is Table
    assert 3 == len(results), len(results)

    # test with parameters
    name = 'name'
    output_file = 'output'
    output_format = 'votable'
    verbose = True
    dump_to_file = True
    background = True

    job = tap.launch_job_async(query,
                               name=name,
                               output_file=output_file,
                               output_format=output_format,
                               verbose=verbose,
                               dump_to_file=dump_to_file,
                               background=background)

    assert job is not None
    assert job.async_ is True
    assert job.get_phase() == "EXECUTING" if background else "COMPLETED"
    assert job.failed is False
    assert job.use_names_over_ids is True

    # results
    results = job.get_results()

    assert type(results) is Table
    assert 3 == len(results), len(results)


@patch.object(TapPlus, 'launch_job_async')
def test_launch_async_job_exception(mock_launch_job_async, caplog):
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)
    query = "select alpha, delta, source_id, table1_oid from caca"

    mock_launch_job_async.side_effect = HTTPError("launch_job_async HTTPError")

    tap.launch_job_async(query, output_format="votable")

    mssg = "Query failed: select alpha, delta, source_id, table1_oid from caca: HTTP error: launch_job_async HTTPError"
    assert caplog.records[0].msg == mssg

    mock_launch_job_async.side_effect = Exception("launch_job_async Exception")

    tap.launch_job_async(query, output_format="votable")

    mssg = "Query failed: select alpha, delta, source_id, table1_oid from caca, launch_job_async Exception"
    assert caplog.records[1].msg == mssg


def test_list_async_jobs():
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='GET', context=None, body=JOBS_ASYNC_DATA, headers=None)

    conn_handler.set_default_response(responseLaunchJob)
    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    jobs = tap.list_async_jobs()

    assert jobs is not None
    assert 0 == len(jobs), len(jobs)


@pytest.mark.parametrize(('table_name', 'expected_table'), [
    (None, 'q1.mer_catalogue'),
    ('dr1.mer_catalogue_wide_survey', 'dr1.mer_catalogue_wide_survey'),
])
def test_cone_search_catalogue(table_name, expected_table):
    euclid = EuclidClass(show_server_messages=False)
    kwargs = {} if table_name is None else {'table_name': table_name}

    with patch.object(TapPlus, 'launch_job') as launch_job:
        euclid.cone_search(SKYCOORD, radius=RADIUS, **kwargs)

    query = ' '.join(launch_job.call_args.kwargs['query'].split())
    assert f'FROM {expected_table} WHERE' in query


def test_cone_search_sync():
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body=JOB_DATA, headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    job = tap.cone_search(SKYCOORD, radius=RADIUS, output_format='votable')
    assert job is not None, "Expected a valid job"
    assert job.async_ is False, "Expected a synchronous job"
    assert job.get_phase() == 'COMPLETED', "Wrong job phase. Expected: %s, found %s" % (
        'COMPLETED', job.get_phase())
    assert job.failed is False, "Wrong job status (set Failed = True)"
    # results
    results = job.get_results()
    assert len(results) == 3, "Wrong job results (num rows). Expected: %d, found %d" % (3, len(results))
    __check_results_column(results, 'alpha', 'alpha', None, np.float64)
    __check_results_column(results, 'delta', 'delta', None, np.float64)
    __check_results_column(results, 'source_id', 'source_id', None, object)
    __check_results_column(results, 'table1_oid', 'table1_oid', None, np.int32)

    job = tap.cone_search(SKYCOORD, radius=RADIUS, output_format='votable',
                          columns=('alpha', 'delta', 'source_id', 'table1_oid'))
    assert job is not None, "Expected a valid job"
    results = job.get_results()
    assert len(results) == 3, "Wrong job results (num rows). Expected: %d, found %d" % (3, len(results))


def test_cone_search_errors():
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body=JOB_DATA, headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    with pytest.raises(ValueError, match="Invalid ra or dec column names: 'None' and 'dec'"):
        tap.cone_search(SKYCOORD, radius=RADIUS, table_name="", ra_column_name=None, dec_column_name="dec",
                        output_format='votable')
    with pytest.raises(ValueError, match="Invalid ra or dec column names: '' and 'dec'"):
        tap.cone_search(SKYCOORD, radius=RADIUS, table_name="", ra_column_name="", dec_column_name="dec",
                        output_format='votable')

    with pytest.raises(ValueError, match="Invalid ra or dec column names: 'ra' and 'None'"):
        tap.cone_search(SKYCOORD, radius=RADIUS, table_name="", ra_column_name="ra", dec_column_name=None,
                        output_format='votable')

    with pytest.raises(ValueError, match="Invalid ra or dec column names: 'ra' and ''"):
        tap.cone_search(SKYCOORD, radius=RADIUS, table_name="", ra_column_name="ra", dec_column_name="",
                        output_format='votable')


def test_cone_search_async():
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)
    jobid = '12345'

    # Launch response
    responseLaunchJob = DummyResponse(303)
    # list of list (httplib implementation for headers in response)
    launchResponseHeaders = [['location', 'http://test:1111/tap/async/' + jobid]]
    responseLaunchJob.set_data(method='POST', headers=launchResponseHeaders)
    conn_handler.set_default_response(responseLaunchJob)

    # Phase response
    responsePhase = DummyResponse(200)
    responsePhase.set_data(method='GET', body="COMPLETED")
    req = "async/" + jobid + "/phase"
    conn_handler.set_response(req, responsePhase)

    # Results response
    responseResultsJob = DummyResponse(200)
    responseResultsJob.set_data(method='GET', body=JOB_DATA)
    req = "async/" + jobid + "/results/result"
    conn_handler.set_response(req, responseResultsJob)

    euclid = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)
    job = euclid.cone_search(SKYCOORD, radius=RADIUS, async_job=True, output_format='votable')

    assert job is not None, "Expected a valid job"
    assert job.async_ is True, "Expected an asynchronous job"
    assert job.get_phase() == 'COMPLETED', \
        "Wrong job phase. Expected: %s, found %s" % \
        ('COMPLETED', job.get_phase())
    assert job.failed is False, "Wrong job status (set Failed = True)"
    # results
    results = job.get_results()
    assert len(results) == 3, "Wrong job results (num rows). Expected: %d, found %d" % (3, len(results))
    __check_results_column(results, 'alpha', 'alpha', None, np.float64)
    __check_results_column(results, 'delta', 'delta', None, np.float64)
    __check_results_column(results, 'source_id', 'source_id', None, object)
    __check_results_column(results, 'table1_oid', 'table1_oid', None, np.int32)


def __check_results_column(results, columnName, description, unit, dataType):
    c = results[columnName]
    assert c.description == description, \
        "Wrong description for results column '%s'. Expected: '%s', found '%s'" % (
            columnName, description, c.description)
    assert c.unit == unit, "Wrong unit for results column '%s'. Expected: '%s', found '%s'" % (
        columnName, unit, c.unit)
    assert c.dtype == dataType, \
        "Wrong dataType for results column '%s'. Expected: '%s', found '%s'" % (columnName, dataType, c.dtype)


def test_get_product_list():
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body=TEST_GET_PRODUCT_LIST, headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)
    results = tap.get_product_list(observation_id='13', product_type='DpdNirStackedFrame')
    # results
    assert results is not None, "Expected a valid table"

    assert len(results) == 4, "Wrong job results (num rows). Expected: %d, found %d" % (4, len(results))
    __check_results_column(results, 'observation_id', None, None, np.dtype('U255'))
    __check_results_column(results, 'observation_stk_oid', None, None, np.int64)

    for product_type in conf.OBSERVATION_STACK_PRODUCTS:
        results = tap.get_product_list(observation_id='13', product_type=product_type)
        assert results is not None, "Expected a valid table"

    for product_type in conf.BASIC_DOWNLOAD_DATA_PRODUCTS:
        results = tap.get_product_list(observation_id='13', product_type=product_type)
        assert results is not None, "Expected a valid table"
        if product_type == 'DPdMerFinalCatalog':
            assert any(c.lower() == 'file_name_list' or 'file_name' for c in results.colnames), \
                "Expected file_name_list column for DPdMerFinalCatalog"

    for product_type in conf.MER_SEGMENTATION_MAP_PRODUCTS:
        results = tap.get_product_list(observation_id='13', product_type=product_type)
        assert results is not None, "Expected a valid table"

    for product_type in conf.RAW_FRAME_PRODUCTS:
        results = tap.get_product_list(observation_id='13', product_type=product_type)
        assert results is not None, "Expected a valid table"

    for product_type in conf.CALIBRATED_FRAME_PRODUCTS:
        results = tap.get_product_list(observation_id='13', product_type=product_type)
        assert results is not None, "Expected a valid table"

    for product_type in conf.FRAME_CATALOG_PRODUCTS:
        results = tap.get_product_list(observation_id='13', product_type=product_type)
        assert results is not None, "Expected a valid table"

    for product_type in conf.COMBINED_SPECTRA_PRODUCTS:
        results = tap.get_product_list(observation_id='13', product_type=product_type)
        assert results is not None, "Expected a valid table"

    for product_type in conf.SIR_SCIENCE_FRAME_PRODUCTS:
        results = tap.get_product_list(observation_id='13', product_type=product_type)
        assert results is not None, "Expected a valid table"

    ##############

    for product_type in conf.SIR_SCIENCE_FRAME_PRODUCTS:
        results = tap.get_product_list(observation_id='13', product_type=product_type, dsr_part1='CALBLOCK',
                                       verbose=True)
        assert results is not None, "Expected a valid table"

    for product_type in conf.SIR_SCIENCE_FRAME_PRODUCTS:
        results = tap.get_product_list(observation_id='13', product_type=product_type, dsr_part1='CALBLOCK',
                                       dsr_part2='PV-023', verbose=True)
        assert results is not None, "Expected a valid table"

    for product_type in conf.SIR_SCIENCE_FRAME_PRODUCTS:
        results = tap.get_product_list(observation_id='13', product_type=product_type, dsr_part1='CALBLOCK',
                                       dsr_part2='PV-023', dsr_part3=1, verbose=True)
        assert results is not None, "Expected a valid table"

    for product_type in conf.SIR_SCIENCE_FRAME_PRODUCTS:
        results = tap.get_product_list(observation_id='13', product_type=product_type, dsr_part2='PV-023', dsr_part3=1,
                                       verbose=True)
        assert results is not None, "Expected a valid table"

    # use parameter schema
    for product_type in conf.SIR_SCIENCE_FRAME_PRODUCTS:
        results = tap.get_product_list(observation_id='13', product_type=product_type, schema='dr1', dsr_part2='PV-023',
                                       dsr_part3=1, verbose=True)
        assert results is not None, "Expected a valid table"


def test_not_overlaping_values_in_product_groups():
    # Test that no product appears in multiple groups
    product_groups = {
        "OBSERVATION_STACK_PRODUCTS": conf.OBSERVATION_STACK_PRODUCTS,
        "BASIC_DOWNLOAD_DATA_PRODUCTS": conf.BASIC_DOWNLOAD_DATA_PRODUCTS,
        "RAW_FRAME_PRODUCTS": conf.RAW_FRAME_PRODUCTS,
        "MER_SEGMENTATION_MAP_PRODUCTS": conf.MER_SEGMENTATION_MAP_PRODUCTS,
        "CALIBRATED_FRAME_PRODUCTS": conf.CALIBRATED_FRAME_PRODUCTS,
        "FRAME_CATALOG_PRODUCTS": conf.FRAME_CATALOG_PRODUCTS,
        "COMBINED_SPECTRA_PRODUCTS": conf.COMBINED_SPECTRA_PRODUCTS,
        "SIR_SCIENCE_FRAME_PRODUCTS": conf.SIR_SCIENCE_FRAME_PRODUCTS,
        "MOSAIC_PRODUCTS": conf.MOSAIC_PRODUCTS
    }

    seen = {}

    for group_name, products in product_groups.items():
        for product in products:
            assert product not in seen, (
                f"{product} is present in both "
                f"{seen[product]} and {group_name}"
            )
            seen[product] = group_name

    assert len(seen) == 31


def test_get_product_list_by_tile_index():
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body=TEST_GET_PRODUCT_LIST, headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)
    results = tap.get_product_list(tile_index='13', product_type='DpdMerBksMosaic')
    # results
    assert results is not None, "Expected a valid table"

    assert len(results) == 4, "Wrong job results (num rows). Expected: %d, found %d" % (4, len(results))
    __check_results_column(results, 'observation_id', None, None, np.dtype('U255'))
    __check_results_column(results, 'observation_stk_oid', None, None, np.int64)

    for product_type in conf.MOSAIC_PRODUCTS:
        results = tap.get_product_list(tile_index='13', product_type=product_type)
        assert results is not None, "Expected a valid table"

    for product_type in conf.BASIC_DOWNLOAD_DATA_PRODUCTS:
        results = tap.get_product_list(tile_index='13', product_type=product_type)
        assert results is not None, "Expected a valid table"

    for product_type in conf.COMBINED_SPECTRA_PRODUCTS:
        results = tap.get_product_list(tile_index='13', product_type=product_type)
        assert results is not None, "Expected a valid table"

    for product_type in conf.MER_SEGMENTATION_MAP_PRODUCTS:
        results = tap.get_product_list(tile_index='13', product_type=product_type)
        assert results is not None, "Expected a valid table"


def test_get_product_list_errors():
    tap = EuclidClass()

    with pytest.raises(ValueError, match="Missing required argument: 'product_type'"):
        tap.get_product_list(observation_id='13', product_type=None)

    with pytest.raises(ValueError,
                       match="Missing required argument: 'observation_id'; Missing required argument: 'tile_id'"):
        tap.get_product_list(observation_id=None, tile_index=None, product_type='DpdNirStackedFrame')

    with pytest.raises(ValueError, match="Incompatible: 'observation_id' and 'tile_id'. Use only one."):
        tap.get_product_list(observation_id='13', tile_index='13', product_type='DpdNirStackedFrame')

    with pytest.raises(ValueError, match="Invalid product type DpdNirStackedFrame."):
        tap.get_product_list(tile_index='13', product_type='DpdNirStackedFrame')

    with pytest.raises(ValueError, match="Missing required argument: 'product_type'"):
        tap.get_product_list(tile_index='13', product_type=None)

    with pytest.raises(ValueError, match="Invalid product type DpdMerBksMosaic."):
        tap.get_product_list(observation_id='13', product_type='DpdMerBksMosaic')


def test_get_product_by_product_id(tmp_path_factory, capsys):
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    result = tap.get_product(product_id='123456789', output_file=None)

    assert result is not None

    now = datetime.now()
    dirs = glob.glob(os.path.join(os.getcwd(), "temp_" + now.strftime("%Y%m%d") + '_*'))

    assert len(dirs) == 1
    assert dirs[0] is not None

    remove_temp_dir()

    fits_file = os.path.join(tmp_path_factory.mktemp("euclid_tmp"), 'my_fits_file.fits')

    captured = capsys.readouterr()

    result = tap.get_product(product_id='123456789', output_file=fits_file, verbose=True)

    assert result is not None

    captured = capsys.readouterr()

    file_path = captured.out.splitlines()[0].replace('Product output file: ', '')
    assert os.path.exists(file_path)

    remove_temp_dir()

    result = tap.get_product(product_id='123456789', output_file=None, verbose=True)

    assert result is not None

    captured = capsys.readouterr()

    file_path = captured.out.splitlines()[0].replace('Product output file: ', '')
    assert os.path.exists(file_path)
    assert '123456789' in file_path

    remove_temp_dir()

    # Multiple product ids
    result = tap.get_product(product_id='123456789,987654321', output_file=None)

    assert result is not None

    now = datetime.now()
    dirs = glob.glob(os.path.join(os.getcwd(), "temp_" + now.strftime("%Y%m%d") + '_*'))

    assert len(dirs) == 1
    assert dirs[0] is not None

    assert os.path.exists(os.path.join(dirs[0], 'get_product_output.zip'))

    remove_temp_dir()

    result = tap.get_product(product_id=['123456789', '987654321'], output_file=None)

    assert result is not None

    now = datetime.now()
    dirs = glob.glob(os.path.join(os.getcwd(), "temp_" + now.strftime("%Y%m%d") + '_*'))

    assert len(dirs) == 1
    assert dirs[0] is not None

    assert os.path.exists(os.path.join(dirs[0], 'get_product_output.zip'))

    remove_temp_dir()


def test_get_product_by_product_id_data_set_release(tmp_path_factory):
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    result = tap.get_product(product_id='123456789', output_file=None, dsr_part1='CALBLOCK',
                             dsr_part2='PV-023', dsr_part3=1)

    assert result is not None

    now = datetime.now()
    dirs = glob.glob(os.path.join(os.getcwd(), "temp_" + now.strftime("%Y%m%d") + '_*'))

    assert len(dirs) == 1
    assert dirs[0] is not None

    remove_temp_dir()

    fits_file = os.path.join(tmp_path_factory.mktemp("euclid_tmp"), 'my_fits_file.fits')

    result = tap.get_product(product_id='123456789', output_file=fits_file, dsr_part1='CALBLOCK',
                             dsr_part2='PV-023', dsr_part3=1)

    assert result is not None


def test_get_product(capsys):
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    result = tap.get_product(file_name='EUC_SIM_NISRGS180-8-1_20220722T094150.427Z_PV023_NISP-S_8_18_0.fits',
                             output_file=None, verbose=True)

    assert result is not None

    captured = capsys.readouterr()

    now = datetime.now()
    dirs = glob.glob(os.path.join(os.getcwd(), "temp_" + now.strftime("%Y%m%d") + '_*'))

    assert len(dirs) == 1
    assert dirs[0] is not None

    file_path = captured.out.splitlines()[0].replace('Product output file: ', '')
    assert os.path.exists(file_path)
    assert 'EUC_SIM_NISRGS180-8-1_20220722T094150.427Z_PV023_NISP-S_8_18_0' in file_path

    remove_temp_dir()

    # Multiple product ids
    result = tap.get_product(file_name='uno.fits,dos.fits', output_file=None)

    assert result is not None

    now = datetime.now()
    dirs = glob.glob(os.path.join(os.getcwd(), "temp_" + now.strftime("%Y%m%d") + '_*'))

    assert len(dirs) == 1
    assert dirs[0] is not None

    assert os.path.exists(os.path.join(dirs[0], 'get_product_output.zip'))

    remove_temp_dir()

    result = tap.get_product(file_name=['uno.fits', 'dos.fits'], output_file=None)

    assert result is not None

    now = datetime.now()
    dirs = glob.glob(os.path.join(os.getcwd(), "temp_" + now.strftime("%Y%m%d") + '_*'))

    assert len(dirs) == 1
    assert dirs[0] is not None

    assert os.path.exists(os.path.join(dirs[0], 'get_product_output.zip'))

    remove_temp_dir()


@patch.object(TapPlus, 'load_data')
def test_get_product_with_list_of_filenames(mock_load_data, tmp_path_factory):
    """
    Test that get_product accepts a list for file_name and converts it into
    a comma-separated string, while ensuring a real output file exists so
    __extract_file doesn't fail.
    """

    # Set up the enviornment
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)

    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)
    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    # Mock: create the file
    def _fake_load_data(*args, **kwargs):
        output_file = kwargs.get("output_file")
        # Create a dummy fits and directory
        of = Path(output_file)
        of.parent.mkdir(parents=True, exist_ok=True)
        of.write_bytes(b"SIMPLE  =                    T\nEND\n")
        return None

    mock_load_data.side_effect = _fake_load_data

    # Input a as file names list
    filenames = ["file1.fits", "file2.fits", "file3.fits", "file4.fits"]

    # Force an output name with .fits so that the extractor treats it as 1 file
    out_dir = tmp_path_factory.mktemp("euclid_tmp")
    output_file = str(out_dir / "dummy.fits")

    result = tap.get_product(file_name=filenames, output_file=output_file)

    # Must return a list of files (at least the one we created)
    assert result is not None
    assert isinstance(result, list)
    assert len(result) >= 1
    assert result[0].endswith(".fits")

    # Verify that FILE_NAME is correct
    kwargs = mock_load_data.call_args.kwargs
    params_dict = kwargs.get("params_dict")
    assert params_dict["FILE_NAME"] == "file1.fits,file2.fits,file3.fits,file4.fits"
    assert params_dict["RETRIEVAL_TYPE"] == "FILE"

    result = tap.get_product(file_name=filenames)

    assert result is not None

    now = datetime.now()
    dirs = glob.glob(os.path.join(os.getcwd(), "temp_" + now.strftime("%Y%m%d") + '_*'))

    assert len(dirs) == 1
    assert dirs[0] is not None

    assert os.path.exists(os.path.join(dirs[0], 'get_product_output.zip'))

    remove_temp_dir()


def test_get_product_exceptions():
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    with pytest.raises(ValueError, match="'file_name' and 'product_id' are both None"):
        tap.get_product(file_name=None, product_id=None, output_file=None)


@patch.object(TapPlus, 'load_data')
def test_get_product_exceptions_2(mock_load_data, caplog):
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    mock_load_data.side_effect = HTTPError("launch_job_async HTTPError")

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    tap.get_product(file_name='hola.fits', output_file=None)

    mssg = "Cannot retrieve products for file_name hola.fits or product_id None. HTTP error: launch_job_async HTTPError"
    assert caplog.records[0].msg == mssg

    mock_load_data.side_effect = Exception("launch_job_async Exception")

    tap.get_product(file_name='hola.fits', output_file=None)

    mssg = "Cannot retrieve products for file_name hola.fits or product_id None: launch_job_async Exception"
    assert caplog.records[1].msg == mssg

    now = datetime.now()
    dirs = glob.glob(os.path.join(os.getcwd(), "temp_" + now.strftime("%Y%m%d") + '_*'))

    assert len(dirs) == 1
    assert dirs[0] is not None

    remove_temp_dir()


def test_get_observation_products(tmp_path_factory):
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    result = tap.get_observation_products(id='13', product_type='observation', filter='VIS', output_file=None)

    assert result is not None

    remove_temp_dir()

    result = tap.get_observation_products(id='13', product_type='mosaic', filter='VIS', output_file=None)

    assert result is not None

    now = datetime.now()
    dirs = glob.glob(os.path.join(os.getcwd(), "temp_" + now.strftime("%Y%m%d") + '_*'))

    assert len(dirs) == 1
    assert dirs[0] is not None

    remove_temp_dir()

    fits_file = os.path.join(tmp_path_factory.mktemp("euclid_tmp"), 'my_fits_file.fits')

    result = tap.get_observation_products(id='13', product_type='mosaic', filter='VIS', output_file=fits_file)

    assert result is not None

    remove_temp_dir()


def test_get_observation_products_data_set_release(tmp_path_factory):
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    result = tap.get_observation_products(id='13', product_type='observation', filter='VIS', output_file=None,
                                          dsr_part1='CALBLOCK', dsr_part2='PV-023', dsr_part3=1)

    assert result is not None

    remove_temp_dir()

    result = tap.get_observation_products(id='13', product_type='mosaic', filter='VIS', output_file=None,
                                          dsr_part1='CALBLOCK', dsr_part2='PV-023', dsr_part3=1)

    assert result is not None

    now = datetime.now()
    dirs = glob.glob(os.path.join(os.getcwd(), "temp_" + now.strftime("%Y%m%d") + '_*'))

    assert len(dirs) == 1
    assert dirs[0] is not None

    remove_temp_dir()

    fits_file = os.path.join(tmp_path_factory.mktemp("euclid_tmp"), 'my_fits_file.fits')

    result = tap.get_observation_products(id='13', product_type='mosaic', filter='VIS', output_file=fits_file,
                                          dsr_part1='CALBLOCK', dsr_part2='PV-023', dsr_part3=1)

    assert result is not None

    remove_temp_dir()


def test_get_observation_products_exceptions():
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    with pytest.raises(ValueError, match="Missing required argument: 'observation_id'"):
        tap.get_observation_products(id=None, product_type='observation', filter='VIS', output_file=None)

    with pytest.raises(ValueError, match="Missing required argument: 'product_type'"):
        tap.get_observation_products(id='12', product_type=None, filter='VIS', output_file=None)

    with pytest.raises(ValueError, match="Invalid product type XXXXXXXX. Valid values: \\['observation', 'mosaic'\\]"):
        tap.get_observation_products(id='12', product_type='XXXXXXXX', filter='VIS', output_file=None)


@patch.object(TapPlus, 'load_data')
def test_get_observation_products_exceptions_2(mock_load_data, caplog):
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    mock_load_data.side_effect = HTTPError("launch_job_async HTTPError")

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    tap.get_observation_products(id='12345', product_type='observation', filter='VIS', output_file=None)

    mssg = "Cannot retrieve products for observation 12345. HTTP error: launch_job_async HTTPError"
    assert caplog.records[0].msg == mssg

    mock_load_data.side_effect = Exception("launch_job_async Exception")

    tap.get_observation_products(id='12345', product_type='observation', filter='VIS', output_file=None)

    mssg = "Cannot retrieve products for observation 12345: launch_job_async Exception"
    assert caplog.records[1].msg == mssg

    remove_temp_dir()


def test_get_cutout(capsys):
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='cutout', client_id='ASTROQUERY',
                       connhandler=conn_handler)

    cutout_handler = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                             connhandler=conn_handler)
    # tap.set_cutout_context()
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    c = coordinates.SkyCoord("187.89d 29.54d", frame='icrs')
    r = 1 * u.arcmin

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, cutout_handler=cutout_handler,
                      show_server_messages=False)

    result = tap.get_cutout(
        file_path='/data/repository/NIR/19704/EUC_NIR_W-STACK_NIR-J-19704_20190718T001858.5Z_00.00.fits',
        coordinate=c, radius=r, output_file=None, verbose=True)

    assert result is not None

    captured = capsys.readouterr()

    file_path = captured.out.splitlines()[0].replace('Cutout output file: ', '')
    assert os.path.exists(file_path)

    remove_temp_dir()


def test_get_cutout_exception():
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='cutout', client_id='ASTROQUERY',
                       connhandler=conn_handler)

    cutout_handler = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                             connhandler=conn_handler)
    # tap.set_cutout_context()
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    c = coordinates.SkyCoord("187.89d 29.54d", frame='icrs')
    r = 1 * u.arcmin
    file_path = '/data/repository/NIR/19704/EUC_NIR_W-STACK_NIR-J-19704_20190718T001858.5Z_00.00.fits'

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, cutout_handler=cutout_handler,
                      show_server_messages=False)

    with pytest.raises(ValueError, match="Radius cannot be greater than 30 arcminutes"):
        tap.get_cutout(file_path=file_path, coordinate=c, radius=100 * u.arcmin,
                       output_file=None)

    with pytest.raises(ValueError, match="Missing required argument"):
        tap.get_cutout(file_path=None, coordinate=c, radius=r, output_file=None)

    with pytest.raises(ValueError, match="Missing required argument"):
        tap.get_cutout(file_path=file_path, coordinate=None, radius=r, output_file=None)

    with pytest.raises(ValueError, match="Missing required argument"):
        tap.get_cutout(file_path=file_path, coordinate=c, radius=None, output_file=None)


@patch.object(TapPlus, 'load_data')
def test_get_cutout_exceptions_2(mock_load_data, caplog):
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='cutout', client_id='ASTROQUERY',
                       connhandler=conn_handler)

    cutout_handler = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                             connhandler=conn_handler)
    # tap.set_cutout_context()
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, cutout_handler=cutout_handler,
                      show_server_messages=False)

    mock_load_data.side_effect = HTTPError("launch_job_async HTTPError")

    tap.get_cutout(file_path='hola.fits', coordinate=SKYCOORD, radius=1 * u.arcmin,
                   output_file=None)

    mssg = ("Cannot retrieve the product for file_path hola.fits. HTTP error: "
            "launch_job_async HTTPError")
    assert caplog.records[0].msg == mssg

    mock_load_data.side_effect = Exception("launch_job_async Exception")

    tap.get_cutout(file_path='hola.fits', coordinate=SKYCOORD, radius=1 * u.arcmin,
                   output_file=None)

    mssg = ("Cannot retrieve the product for file_path hola.fits: launch_job_async "
            "Exception")
    assert caplog.records[1].msg == mssg


@pytest.mark.filterwarnings('ignore:')
@patch.object(TapPlus, 'load_data')
def test_get_spectrum(mock_load_data, tmp_path_factory, capsys):
    def _fake_load_data(*args, **kwargs):
        output_file = kwargs.get("output_file")
        shutil.copy2(SINGLE_GET_SPECTRUM, Path(output_file))
        return None

    mock_load_data.side_effect = _fake_load_data

    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    result = tap.get_spectrum(ids='1499442653027920313', schema='sedm_sc8', output_file=None)

    assert result is not None
    assert len(result) == 2
    assert "SPECTRA_RGS-sedm 1499442653027920313.fits" in result[0]
    assert "SPECTRA_BGS-sedm 1499442653027920313.fits" in result[1]

    now = datetime.now(timezone.utc)
    dirs = glob.glob(os.path.join(os.getcwd(), "temp_" + now.strftime("%Y%m%d") + '_*'))

    assert len(dirs) == 1
    assert dirs[0] is not None

    remove_temp_dir()

    fits_file = os.path.join(tmp_path_factory.mktemp("euclid_tmp"), 'my_fits_file.zip')

    result = tap.get_spectrum(ids='1499442653027920313', schema='sedm_sc8', output_file=fits_file)
    assert os.path.exists(fits_file)

    assert result is not None
    assert len(result) == 2
    assert "SPECTRA_RGS-sedm 1499442653027920313.fits" in result[0]
    assert "SPECTRA_BGS-sedm 1499442653027920313.fits" in result[1]

    remove_temp_dir()

    result = tap.get_spectrum(ids='1499442653027920313', schema='sedm_sc8', output_file=None, verbose=True)

    assert result is not None
    assert len(result) == 2
    assert "SPECTRA_RGS-sedm 1499442653027920313.fits" in result[0]
    assert "SPECTRA_BGS-sedm 1499442653027920313.fits" in result[1]

    captured = capsys.readouterr()

    file_path = captured.out.splitlines()[1].replace('Spectra output file: ', '')
    assert os.path.exists(file_path)
    assert os.path.basename(file_path) == '1499442653027920313.fits.zip'

    remove_temp_dir()

    fits_file = os.path.join(tmp_path_factory.mktemp("euclid_tmp"), 'my_fits_file.fits')

    result = tap.get_spectrum(ids='1499442653027920313', schema='sedm_sc8', linking_parameter="SOURCE_ID",
                              output_file=fits_file)

    assert result is not None
    assert len(result) == 2
    assert "SPECTRA_RGS-sedm 1499442653027920313.fits" in result[0]
    assert "SPECTRA_BGS-sedm 1499442653027920313.fits" in result[1]

    remove_temp_dir()

    fits_file = os.path.join(tmp_path_factory.mktemp("euclid_tmp"), 'my_fits_file.zip')

    result = tap.get_spectrum(ids='1499442653027920313', schema='sedm_sc8', linking_parameter="SOURCEPATCH_ID",
                              output_file=fits_file)

    assert result is not None
    assert len(result) == 2
    assert "SPECTRA_RGS-sedm 1499442653027920313.fits" in result[0]
    assert "SPECTRA_BGS-sedm 1499442653027920313.fits" in result[1]

    remove_temp_dir()

    # Check int value
    fits_file = os.path.join(tmp_path_factory.mktemp("euclid_tmp"), 'my_fits_file.zip')

    result = tap.get_spectrum(ids=1499442653027920313, schema='sedm_sc8', linking_parameter="SOURCEPATCH_ID",
                              output_file=fits_file)

    assert result is not None
    assert len(result) == 2
    assert "SPECTRA_RGS-sedm 1499442653027920313.fits" in result[0]
    assert "SPECTRA_BGS-sedm 1499442653027920313.fits" in result[1]

    remove_temp_dir()

    fits_file = os.path.join(tmp_path_factory.mktemp("euclid_tmp"), 'my_fits_file.zip')

    result = tap.get_spectrum(ids=1499442653027920313)

    assert result is not None
    assert len(result) == 2
    assert "SPECTRA_RGS-sedm 1499442653027920313.fits" in result[0]
    assert "SPECTRA_BGS-sedm 1499442653027920313.fits" in result[1]

    remove_temp_dir()


@pytest.mark.filterwarnings('ignore:')
@patch.object(TapPlus, 'load_data')
def test_get_spectrum_multiple(mock_load_data, tmp_path_factory, capsys):
    def _fake_load_data(*args, **kwargs):
        output_file = kwargs.get("output_file")
        shutil.copy2(MULTIPLE_GET_SPECTRUM, Path(output_file))
        return None

    mock_load_data.side_effect = _fake_load_data

    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    result = tap.get_spectrum(ids='1499442653027920313,1500431128027836270', schema='sedm_sc8', output_file=None,
                              verbose=True)

    assert result is not None
    assert len(result) == 2
    assert "SPECTRA_RGS_COMBINED.fits" in result[0]
    assert "SPECTRA_BGS_COMBINED.fits" in result[1]

    captured = capsys.readouterr()

    file_path = captured.out.splitlines()[0].replace('Spectra output file: ', '')
    assert os.path.exists(file_path)
    assert os.path.basename(file_path) == 'get_spectrum_output.zip'

    remove_temp_dir()

    # A list of ids

    capsys.readouterr()

    result = tap.get_spectrum(ids=['1499442653027920313', '1500431128027836270'], schema='sedm_sc8', output_file=None,
                              verbose=True)

    assert result is not None
    assert len(result) == 2
    assert "SPECTRA_RGS_COMBINED.fits" in result[0]
    assert "SPECTRA_BGS_COMBINED.fits" in result[1]

    captured = capsys.readouterr()

    file_path = captured.out.splitlines()[0].replace('Spectra output file: ', '')
    assert os.path.exists(file_path)
    assert os.path.basename(file_path) == 'get_spectrum_output.zip'

    remove_temp_dir()

    ids = ['sedm 1499442653027920313'] * 2000

    with pytest.raises(ValueError, match="Invalid number of ids:  2000 > 1000"):
        tap.get_spectrum(ids=ids, schema='sedm_sc8', output_file=None, verbose=True)

    message = "Missing data release in: ids = 1499442653027920313,1500431128027836270 and schema = None"
    with pytest.raises(ValueError, match=message):
        tap.get_spectrum(ids='1499442653027920313,1500431128027836270', schema=None, output_file=None, verbose=True)


@patch.object(TapPlus, 'load_data')
def test_get_spectrum_exceptions_2(mock_load_data, caplog):
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    mock_load_data.side_effect = HTTPError("launch_job_async HTTPError")

    tap.get_spectrum(ids='2417660845403252054', schema='sedm_sc8', output_file=None)

    mssg = ("Cannot retrieve spectrum for source_id 2417660845403252054, schema sedm_sc8. HTTP error: launch_job_async "
            "HTTPError")
    assert caplog.records[0].msg == mssg

    mock_load_data.side_effect = Exception("launch_job_async Exception")

    tap.get_spectrum(ids='2417660845403252054', schema='sedm_sc8', output_file=None)

    mssg = "Cannot retrieve spectrum for source_id 2417660845403252054, schema sedm_sc8: launch_job_async Exception"
    assert caplog.records[1].msg == mssg


def test_get_spectrum_exceptions():
    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    responseLaunchJob = DummyResponse(200)
    responseLaunchJob.set_data(method='POST', context=None, body='', headers=None)

    conn_handler.set_default_response(responseLaunchJob)

    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    # if source_id is None or schema is None:

    with pytest.raises(ValueError, match="Missing required argument"):
        tap.get_spectrum(ids=None, schema='sedm_sc8', output_file=None)

    with pytest.raises(ValueError, match="Missing data release in: ids = 2417660845403252054 and schema = None "):
        tap.get_spectrum(ids='2417660845403252054', schema=None, output_file=None)

    with pytest.raises(ValueError, match=(
            "Invalid argument value for 'retrieval_type'. Found hola, expected: 'ALL' or any of \\['SPECTRA_BGS', "
            "'SPECTRA_RGS'\\]")):
        tap.get_spectrum(retrieval_type='hola', ids='2417660845403252054', schema='schema', output_file=None)

    linking_parameter = 'NOT_VALID'
    with pytest.raises(ValueError, match=f"^Invalid linking_parameter value '{linking_parameter}' .*"):
        tap.get_spectrum(ids='2417660845403252054', schema='sedm_sc8', linking_parameter=linking_parameter,
                         output_file='fits_file')


def test_get_valid_le3_configuration_values():
    conn_handler = DummyConnHandler()

    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    response_launch_job = DummyResponse(200)
    response_launch_job.set_data(method='POST', context=None, body=TEST_GET_LE3_VALID_CONFIGURATION, headers=None)

    conn_handler.set_default_response(response_launch_job)

    euclid = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    result = euclid.get_valid_le3_configuration_values()

    assert result is not None
    assert len(result) == 130


@patch.object(EuclidClass, 'get_valid_le3_configuration_values')
def test_get_scientific_data_product_list(mock_get_valid_le3_configuration_values):
    mock_get_valid_le3_configuration_values.return_value = parse_single_table(
        LE3_VALID_CONFIGURATION_FILE_NAME).to_table()

    conn_handler = DummyConnHandler()
    tap_plus = TapPlus(url="http://test:1111/tap", data_context='data', client_id='ASTROQUERY',
                       connhandler=conn_handler)
    # Launch response: we use default response because the query contains decimals
    response_launch_job = DummyResponse(200)
    response_launch_job.set_data(method='POST', context=None, body=TEST_GET_SCIENTIFIC_PRODUCT_LIST, headers=None)

    conn_handler.set_default_response(response_launch_job)

    euclid = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tap_plus, show_server_messages=False)

    results = euclid.get_scientific_product_list(observation_id=11111)
    assert results is not None, "Expected a valid table"

    results = euclid.get_scientific_product_list(tile_index=11111)
    assert results is not None, "Expected a valid table"

    results = euclid.get_scientific_product_list(category='Clusters of Galaxies', group='GrpCatalog',
                                                 product_type='DpdLE3clAmicoAux')
    assert results is not None, "Expected a valid table"

    results = euclid.get_scientific_product_list(category='Weak Lensing Products', group='2PCF',
                                                 product_type='DpdCovarTwoPCFWLClPosPos2D')
    assert results is not None, "Expected a valid table"

    results = euclid.get_scientific_product_list(category='Weak Lensing Products')
    assert results is not None, "Expected a valid table"

    results = euclid.get_scientific_product_list(group='GrpCatalog')
    assert results is not None, "Expected a valid table"

    results = euclid.get_scientific_product_list(category='Weak Lensing Products', group='2PCF')
    assert results is not None, "Expected a valid table"

    results = euclid.get_scientific_product_list(group='2PCF', product_type='DpdCovarTwoPCFWLClPosPos2D')
    assert results is not None, "Expected a valid table"

    results = euclid.get_scientific_product_list(category='Weak Lensing Products',
                                                 product_type='DpdCovarTwoPCFWLClPosPos2D')
    assert results is not None, "Expected a valid table"

    results = euclid.get_scientific_product_list(product_type='DpdCovarTwoPCFWLClPosPos2D')
    assert results is not None, "Expected a valid table"

    ########

    results = euclid.get_scientific_product_list(product_type='DpdCovarTwoPCFWLClPosPos2D', dsr_part1='CALBLOCK',
                                                 verbose=True)
    assert results is not None, "Expected a valid table"

    results = euclid.get_scientific_product_list(product_type='DpdCovarTwoPCFWLClPosPos2D', dsr_part1='CALBLOCK',
                                                 dsr_part2='PV-023', verbose=True)
    assert results is not None, "Expected a valid table"

    results = euclid.get_scientific_product_list(product_type='DpdCovarTwoPCFWLClPosPos2D', dsr_part1='CALBLOCK',
                                                 dsr_part2='PV-023', dsr_part3=1, verbose=True)
    assert results is not None, "Expected a valid table"

    results = euclid.get_scientific_product_list(product_type='DpdCovarTwoPCFWLClPosPos2D', dsr_part1='CALBLOCK',
                                                 dsr_part3=1, verbose=True)
    assert results is not None, "Expected a valid table"

    results = euclid.get_scientific_product_list(product_type='DpdCovarTwoPCFWLClPosPos2D',
                                                 dsr_part2='PV-023', dsr_part3=1, verbose=True)
    assert results is not None, "Expected a valid table"

    results = euclid.get_scientific_product_list(product_type='DpdCovarTwoPCFWLClPosPos2D', dsr_part1='CALBLOCK',
                                                 dsr_part2='PV-023', dsr_part3='latest', verbose=True)
    assert results is not None, "Expected a valid table"

    # use parameter schema
    results = euclid.get_scientific_product_list(product_type='DpdCovarTwoPCFWLClPosPos2D', schema='dr1',
                                                 dsr_part1='CALBLOCK', dsr_part2='PV-023', dsr_part3='latest',
                                                 verbose=True)
    assert results is not None, "Expected a valid table"


@patch.object(EuclidClass, 'get_valid_le3_configuration_values')
def test_get_scientific_data_product_list_exceptions(mock_get_valid_le3_configuration_values):
    mock_get_valid_le3_configuration_values.return_value = parse_single_table(
        LE3_VALID_CONFIGURATION_FILE_NAME).to_table()

    euclid = EuclidClass()

    with pytest.raises(ValueError, match="Include at least one parameter to retrieve a LE3 product."):
        euclid.get_scientific_product_list(observation_id=None, tile_index=None, category=None, group=None,
                                           product_type=None)

    with pytest.raises(ValueError, match="The release is required."):
        euclid.get_scientific_product_list(observation_id=11111, dataset_release=None)

    with pytest.raises(ValueError, match="Incompatible: 'observation_id' and 'tile_id'. Use only one."):
        euclid.get_scientific_product_list(observation_id=11111, tile_index=1234567)

    with pytest.raises(ValueError, match=r"Invalid parameter combination:*."):
        euclid.get_scientific_product_list(observation_id=11111, category='not_valid')

    with pytest.raises(ValueError,
                       match=r"Invalid parameter combination:\ncategory=None\ngroup=not_valid\nproduct_type=None*."):
        euclid.get_scientific_product_list(observation_id=11111, group='not_valid')

    values__ = r"Invalid parameter combination:\ncategory=None\ngroup=None\nproduct_type=not_valid\n\nValid values*."
    with pytest.raises(ValueError, match=values__):
        euclid.get_scientific_product_list(observation_id=11111, product_type='not_valid')

    values__ = r"Invalid parameter combination:\ncategory=Clusters of Galaxies\ngroup=not_valid*."
    with pytest.raises(ValueError, match=values__):
        euclid.get_scientific_product_list(observation_id=11111, category='Clusters of Galaxies',
                                           group='not_valid')

    values__ = r"Invalid parameter combination:\ncategory=Clusters of Galaxies\ngroup=GrpCatalog*."
    with pytest.raises(ValueError, match=values__):
        euclid.get_scientific_product_list(observation_id=11111, category='Clusters of Galaxies',
                                           group='GrpCatalog',
                                           product_type='not_valid')

    values__ = r"Invalid parameter combination:\ncategory=Clusters of Galaxies\ngroup=None\nproduct_type=not_valid*."
    with pytest.raises(ValueError, match=values__):
        euclid.get_scientific_product_list(observation_id=11111, category='Clusters of Galaxies',
                                           product_type='not_valid')

    values__ = r"Invalid parameter combination:\ncategory=None\ngroup=GrpCatalog\nproduct_type=not_valid*."
    with pytest.raises(ValueError, match=values__):
        euclid.get_scientific_product_list(observation_id=11111, group='GrpCatalog', product_type='not_valid')

    with pytest.raises(ValueError,
                       match=r"No valid dsr_part3 value: wrong"):
        euclid.get_scientific_product_list(product_type='DpdCovarTwoPCFWLClPosPos2D', dsr_part1='CALBLOCK',
                                           dsr_part2='PV-023', dsr_part3='wrong', verbose=True)


@patch.object(TapPlus, 'login')
def test_login(mock_login):
    conn_handler = DummyConnHandler()
    tapplus = TapPlus(url="https://test:1111/tap", connhandler=conn_handler)
    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tapplus, show_server_messages=False)
    tap.login(user="user", password="password")
    assert (mock_login.call_count == 4)
    mock_login.side_effect = HTTPError("Login error")
    tap.login(user="user", password="password")
    assert (mock_login.call_count == 5)


@patch.object(TapPlus, 'login_gui')
@patch.object(TapPlus, 'login')
def test_login_gui(mock_login_gui, mock_login):
    conn_handler = DummyConnHandler()
    tapplus = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)
    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tapplus, show_server_messages=False)
    tap.login_gui()
    assert (mock_login_gui.call_count == 3)
    mock_login_gui.side_effect = HTTPError("Login error")
    tap.login(user="user", password="password")
    assert (mock_login.call_count == 1)


@patch.object(TapPlus, 'logout')
def test_logout(mock_logout):
    conn_handler = DummyConnHandler()
    tapplus = TapPlus(url="http://test:1111/tap", connhandler=conn_handler)
    tap = EuclidClass(tap_plus_conn_handler=conn_handler, datalink_handler=tapplus, show_server_messages=False)
    tap.logout()
    assert (mock_logout.call_count == 4)
    mock_logout.side_effect = HTTPError("Login error")
    tap.logout()
    assert (mock_logout.call_count == 5)


def test_get_datalinks(monkeypatch):
    def get_datalinks_monkeypatched(self, ids, linking_parameter, extra_options, verbose):
        return Table()

    # `EuclidClass` is a subclass of `TapPlus`, but it does not inherit
    # `get_datalinks()`, it replaces it with a call to the `get_datalinks()`
    # of its `__eucliddata`.
    monkeypatch.setattr(TapPlus, "get_datalinks", get_datalinks_monkeypatched)
    euclid = EuclidClass(show_server_messages=False)

    result = euclid.get_datalinks(ids=[12345678], verbose=True)
    assert isinstance(result, Table)


def test_get_datalinks_with_metadata(monkeypatch):
    def get_datalinks_monkeypatched(self, ids, linking_parameter, extra_options, verbose):
        table = TapTableMeta()
        table.name = extra_options
        return table

    # `EuclidClass` is a subclass of `TapPlus`, but it does not inherit
    # `get_datalinks()`, it replaces it with a call to the `get_datalinks()`
    # of its `__eucliddata`.
    monkeypatch.setattr(TapPlus, "get_datalinks", get_datalinks_monkeypatched)
    euclid = EuclidClass(show_server_messages=False)

    result = euclid.get_datalinks(ids=[12345678], extra_options='METADATA')
    assert isinstance(result, TapTableMeta)
    assert result.name == "METADATA"


@pytest.mark.parametrize("background", [False, True])
def test_cross_match_basic(monkeypatch, background, cross_match_basic_kwargs, mock_querier_async):
    def load_table_monkeypatched(self, table, verbose):
        tap_table_a = make_table_metadata("schemaA.tableA", "ra", "dec")
        tap_table_b = make_table_metadata("catalogue.mer_catalogue", "right_ascension", "declination")

        return_val = {"schemaA.tableA": tap_table_a, "catalogue.mer_catalogue": tap_table_b}
        return return_val[table]

    monkeypatch.setattr(Tap, "load_table", load_table_monkeypatched)

    job = mock_querier_async.cross_match_basic(**cross_match_basic_kwargs, background=background)
    assert job.async_ is True
    assert job.get_phase() == "EXECUTING" if background else "COMPLETED"
    assert job.failed is False


@pytest.mark.parametrize("background", [False, True])
def test_cross_match_basic_2(monkeypatch, background, cross_match_basic_2_kwargs, mock_querier_async):
    def load_table_monkeypatched(self, table, verbose):
        tap_table_a = make_table_metadata("schemaA.tableA", "ra", "dec")
        tap_table_b = make_table_metadata("catalogue.mer_catalogue", "right_ascension", "declination")

        return_val = {"user_hola.tableA": tap_table_a, "catalogue.mer_catalogue": tap_table_b}
        return return_val[table]

    def update_user_table(self, table_name, list_of_changes, verbose):
        return None

    monkeypatch.setattr(Tap, "load_table", load_table_monkeypatched)
    monkeypatch.setattr(TapPlus, "update_user_table", update_user_table)

    job = mock_querier_async.cross_match_basic(**cross_match_basic_2_kwargs, background=background)
    assert job.async_ is True
    assert job.get_phase() == "EXECUTING" if background else "COMPLETED"
    assert job.failed is False


@pytest.mark.parametrize("background", [False, True])
def test_cross_match_basic_3(monkeypatch, background, mock_querier_async):
    def load_table_monkeypatched_2(self, table, verbose):
        tap_table_a = make_table_metadata("schemaA.tableA", "ra", "dec")
        tap_table_b = make_table_metadata("q1.mer_catalogue", "right_ascension", "declination")

        return_val = {"user_hola.tableA": tap_table_a, "q1.mer_catalogue": tap_table_b}
        return return_val[table]

    def update_user_table(self, table_name, list_of_changes, verbose):
        return None

    monkeypatch.setattr(Tap, "load_table", load_table_monkeypatched_2)
    monkeypatch.setattr(TapPlus, "update_user_table", update_user_table)

    job = mock_querier_async.cross_match_basic(table_a_full_qualified_name="user_hola.tableA", table_a_column_ra="ra",
                                               table_a_column_dec="dec", background=background)
    assert job.async_ is True
    assert job.get_phase() == "EXECUTING" if background else "COMPLETED"
    assert job.failed is False

    radius_quantity = Quantity(value=1.0, unit=u.arcsec)
    job = mock_querier_async.cross_match_basic(table_a_full_qualified_name="user_hola.tableA", table_a_column_ra="ra",
                                               table_a_column_dec="dec", radius=radius_quantity, background=background)
    assert job.async_ is True
    assert job.get_phase() == "EXECUTING" if background else "COMPLETED"
    assert job.failed is False

    radius_quantity = Quantity(value=1.0 / 3600.0, unit=u.deg)
    job = mock_querier_async.cross_match_basic(table_a_full_qualified_name="user_hola.tableA", table_a_column_ra="ra",
                                               table_a_column_dec="dec", radius=radius_quantity, background=background)
    assert job.async_ is True
    assert job.get_phase() == "EXECUTING" if background else "COMPLETED"
    assert job.failed is False


@pytest.mark.parametrize("background", [False, True])
def test_cross_match_basic_wrong_column(monkeypatch, background, mock_querier_async):
    def load_table_monkeypatched(self, table, verbose):
        tap_table_a = make_table_metadata("schemaA.tableA", "ra", "dec")
        tap_table_b = make_table_metadata("q1.mer_catalogue", "right_ascension", "declination")

        return_val = {"schemaA.tableA": tap_table_a, "q1.mer_catalogue": tap_table_b}
        return return_val[table]

    def update_user_table(self, table_name, list_of_changes, verbose):
        return None

    monkeypatch.setattr(Tap, "load_table", load_table_monkeypatched)
    monkeypatch.setattr(TapPlus, "update_user_table", update_user_table)

    error_message = "Please check: columns Wrong_ra or dec not available in the table 'schemaA.tableA'"
    with pytest.raises(ValueError, match=error_message):
        mock_querier_async.cross_match_basic(table_a_full_qualified_name="schemaA.tableA",
                                             table_a_column_ra="Wrong_ra", table_a_column_dec="dec",
                                             background=background)

    error_message = "Please check: columns ra or Wrong_dec not available in the table 'schemaA.tableA'"
    with pytest.raises(ValueError, match=error_message):
        mock_querier_async.cross_match_basic(table_a_full_qualified_name="schemaA.tableA",
                                             table_a_column_ra="ra", table_a_column_dec="Wrong_dec",
                                             background=background)

    error_message = "Invalid ra or dec column names: 'None' and 'dec'"
    with pytest.raises(ValueError, match=error_message):
        mock_querier_async.cross_match_basic(table_a_full_qualified_name="user_hola.tableA", table_a_column_ra="ra",
                                             table_a_column_dec="dec", table_b_column_ra=None, table_b_column_dec="dec",
                                             background=background)

    error_message = "Invalid ra or dec column names: '' and 'dec'"
    with pytest.raises(ValueError, match=error_message):
        mock_querier_async.cross_match_basic(table_a_full_qualified_name="user_hola.tableA", table_a_column_ra="ra",
                                             table_a_column_dec="dec", table_b_column_ra="", table_b_column_dec="dec",
                                             background=background)

    error_message = "Invalid ra or dec column names: 'ra' and 'None'"
    with pytest.raises(ValueError, match=error_message):
        mock_querier_async.cross_match_basic(table_a_full_qualified_name="user_hola.tableA", table_a_column_ra="ra",
                                             table_a_column_dec="dec", table_b_column_ra="ra", table_b_column_dec=None,
                                             background=background)

    error_message = "Invalid ra or dec column names: 'ra' and ''"
    with pytest.raises(ValueError, match=error_message):
        mock_querier_async.cross_match_basic(table_a_full_qualified_name="user_hola.tableA", table_a_column_ra="ra",
                                             table_a_column_dec="dec", table_b_column_ra="ra", table_b_column_dec="",
                                             background=background)


def test_cross_match_basic_exceptions(monkeypatch):
    def load_table_monkeypatched(self, table, verbose):
        raise ValueError(f"Not found schema name in full qualified table: '{table}'")

    def update_user_table(self, table_name, list_of_changes, verbose):
        return None

    euclid = EuclidClass(show_server_messages=False)
    monkeypatch.setattr(Tap, "load_table", load_table_monkeypatched)
    monkeypatch.setattr(TapPlus, "update_user_table", update_user_table)

    error_message = "Not found schema name in full qualified table: 'user_hola.tableA'"
    with pytest.raises(ValueError, match=error_message):
        euclid.cross_match_basic(table_a_full_qualified_name="user_hola.tableA", table_a_column_ra="ra",
                                 table_a_column_dec="dec", background=True)

    # Check invalid input values
    error_message = "Not found schema name in full qualified table: 'hola'"
    with pytest.raises(ValueError, match=error_message):
        euclid.cross_match_basic(table_a_full_qualified_name="hola", table_a_column_ra="ra",
                                 table_a_column_dec="dec")

    error_message = "Schema name is empty in full qualified table: '.table_name'"
    with pytest.raises(ValueError, match=error_message):
        euclid.cross_match_basic(table_a_full_qualified_name=".table_name", table_a_column_ra="ra",
                                 table_a_column_dec="dec")

    error_message = "Not found schema name in full qualified table: 'hola'"
    with pytest.raises(ValueError, match=error_message):
        euclid.cross_match_basic(table_a_full_qualified_name="schema.table_name", table_a_column_ra="ra",
                                 table_a_column_dec="dec", table_b_full_qualified_name="hola", table_b_column_ra="ra",
                                 table_b_column_dec="dec")

    error_message = "Schema name is empty in full qualified table: '.table_name'"
    with pytest.raises(ValueError, match=error_message):
        euclid.cross_match_basic(table_a_full_qualified_name="schema.table_name", table_a_column_ra="ra",
                                 table_a_column_dec="dec", table_b_full_qualified_name=".table_name",
                                 table_b_column_ra="ra",
                                 table_b_column_dec="dec")

    error_message = "Invalid radius value. Found 50.0 arcsec, valid range is: 0.1 to 10.0"
    with pytest.raises(ValueError, match=error_message):
        euclid.cross_match_basic(table_a_full_qualified_name="schema.table_name", table_a_column_ra="ra",
                                 table_a_column_dec="dec", table_b_full_qualified_name="schema.table_name",
                                 radius=50.0)

    error_message = "Invalid radius value. Found 0.01 arcsec, valid range is: 0.1 to 10.0"
    with pytest.raises(ValueError, match=error_message):
        euclid.cross_match_basic(table_a_full_qualified_name="schema.table_name", table_a_column_ra="ra",
                                 table_a_column_dec="dec", table_b_full_qualified_name="schema.table_name",
                                 radius=0.01)

    radius_quantity = Quantity(value=0.01, unit=u.arcsec)
    with pytest.raises(ValueError, match=error_message):
        euclid.cross_match_basic(table_a_full_qualified_name="schema.table_name", table_a_column_ra="ra",
                                 table_a_column_dec="dec", table_b_full_qualified_name="schema.table_name",
                                 radius=radius_quantity)

    radius_quantity = Quantity(value=1.0, unit=u.deg)
    error_message = "Invalid radius value. Found 3600.0 arcsec, valid range is: 0.1 to 10.0"
    with pytest.raises(ValueError, match=error_message):
        euclid.cross_match_basic(table_a_full_qualified_name="schema.table_name", table_a_column_ra="ra",
                                 table_a_column_dec="dec", table_b_full_qualified_name="schema.table_name",
                                 radius=radius_quantity)


def test_load_async_job(mock_querier_async):
    jobid = '1479386030738O'
    name = None
    job = mock_querier_async.load_async_job(jobid=jobid, name=name, verbose=False)

    assert job is not None

    assert job.jobid == jobid


@pytest.mark.parametrize("verbose", [False, True])
def test_query_sia(monkeypatch, verbose):
    def load_data_monkeypatch(self, params_dict, output_file, http_method, verbose):
        return Table.read(TABLE_SIA_FILE_NAME, format='votable')

    monkeypatch.setattr(TapPlus, "load_data", load_data_monkeypatch)
    euclid = EuclidClass(show_server_messages=False)

    coords = SkyCoord(267.78, 65.53, frame="icrs", unit="deg")  # NGC 6505

    table = euclid.query_sia(coordinates=coords, radius=1.0, verbose=verbose)
    assert isinstance(table, Table)
    fn = 'file_name'
    assert table[fn][0] == 'EUC_MER_BGSUB-MOSAIC-VIS_TILE101007315-D84386_20230826T000856.482420Z_00.00.fits.gz'

    table = euclid.query_sia(coordinates=coords, radius=1.0, dsr_part1='CALBLOCK', dsr_part2='PV-023', dsr_part3=1,
                             verbose=verbose)
    assert isinstance(table, Table)
    assert table[fn][0] == 'EUC_MER_BGSUB-MOSAIC-VIS_TILE101007315-D84386_20230826T000856.482420Z_00.00.fits.gz'

    # The coordinate is a string

    coords = "81.1238 17.4175"

    table = euclid.query_sia(coordinates=coords, radius=1.0, verbose=verbose)
    assert isinstance(table, Table)
    fn = 'file_name'
    assert table[fn][0] == 'EUC_MER_BGSUB-MOSAIC-VIS_TILE101007315-D84386_20230826T000856.482420Z_00.00.fits.gz'

    table = euclid.query_sia(coordinates=coords, radius=1.0, dsr_part1='CALBLOCK', dsr_part2='PV-023', dsr_part3=1,
                             verbose=verbose)
    assert isinstance(table, Table)
    assert table[fn][0] == 'EUC_MER_BGSUB-MOSAIC-VIS_TILE101007315-D84386_20230826T000856.482420Z_00.00.fits.gz'

    # the search redius is a Quantity

    table = euclid.query_sia(coordinates=coords, radius=1.0, verbose=verbose)
    assert isinstance(table, Table)
    fn = 'file_name'
    assert table[fn][0] == 'EUC_MER_BGSUB-MOSAIC-VIS_TILE101007315-D84386_20230826T000856.482420Z_00.00.fits.gz'

    table = euclid.query_sia(coordinates=coords, radius=u.Quantity(0.01, u.deg), dsr_part1='CALBLOCK',
                             dsr_part2='PV-023', dsr_part3=1, verbose=verbose)
    assert isinstance(table, Table)
    assert table[fn][0] == 'EUC_MER_BGSUB-MOSAIC-VIS_TILE101007315-D84386_20230826T000856.482420Z_00.00.fits.gz'


def test_query_sia_exceptions(monkeypatch):
    def load_data_monkeypatch(self, params_dict, output_file, http_method, verbose):
        return Table()

    monkeypatch.setattr(TapPlus, "load_data", load_data_monkeypatch)
    euclid = EuclidClass(show_server_messages=False)

    coords = SkyCoord(267.78, 65.53, frame="icrs", unit="deg")  # NGC 6505

    error_message = "Invalid search tyype XX"
    with pytest.raises(ValueError, match=error_message):
        euclid.query_sia(search_type='XX', coordinates=coords, verbose=True)

    error_message = "Invalid instrument XX"
    with pytest.raises(ValueError, match=error_message):
        euclid.query_sia(instrument='XX', coordinates=coords, verbose=True)

    error_message = "For instrument ALL band must be None"
    with pytest.raises(ValueError, match=error_message):
        euclid.query_sia(instrument='ALL', band='XX', coordinates=coords, verbose=True)

    error_message = "Invalid band NIR_H for instrument VIS"
    with pytest.raises(ValueError, match=error_message):
        euclid.query_sia(instrument='VIS', band='NIR_H', coordinates=coords, verbose=True)

    error_message = "Invalid band VIS for instrument NISP"
    with pytest.raises(ValueError, match=error_message):
        euclid.query_sia(instrument='NISP', band='VIS', coordinates=coords, verbose=True)

    error_message = "Invalid calibration 5"
    with pytest.raises(ValueError, match=error_message):
        euclid.query_sia(calibration=5, coordinates=coords, verbose=True)

    error_message = "Search radius is zero or negative: -1.0"
    with pytest.raises(ValueError, match=error_message):
        euclid.query_sia(coordinates=coords, radius=-1.0, verbose=True)

    error_message = "Search radius is zero or negative: 0.0"
    with pytest.raises(ValueError, match=error_message):
        euclid.query_sia(coordinates=coords, radius=0.0, verbose=True)

    error_message = "Invalid coordinates or search radius: None, 1.0"
    with pytest.raises(ValueError, match=error_message):
        euclid.query_sia(coordinates=None, radius=1.0, verbose=True)

    error_message = ("Invalid coordinates or search radius: <SkyCoord (ICRS): (ra, dec) in deg\n    (267.78, 65.53)>, "
                     "None")
    with pytest.raises(ValueError, match=re.escape(error_message)):
        euclid.query_sia(coordinates=coords, radius=None, verbose=True)


def remove_temp_dir():
    dirs = glob.glob('./temp_*')
    for dir_path in dirs:
        try:
            print(dir_path)
            shutil.rmtree(dir_path)
        except OSError as e:
            print("Error: %s : %s" % (dir_path, e.strerror))
