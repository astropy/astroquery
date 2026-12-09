# Licensed under a 3-clause BSD style license - see LICENSE.rst

from collections import OrderedDict
import os
import pytest
import tempfile
import textwrap
import urllib

import astropy.coordinates as coord
from astropy.io import fits
import astropy.io.votable as votable
import astropy.units as u
from astropy.table import Table
import astropy.utils.data as aud
from astropy.logger import log

from ...utils import chunk_read, chunk_report, class_or_instance, commons
from ...utils.process_asyncs import async_to_sync_docstr, async_to_sync
from ...utils.docstr_chompers import remove_sections, prepend_docstr_nosections


class SimpleQueryClass:

    @class_or_instance
    def query(self):
        """ docstring """
        if self is SimpleQueryClass:
            log.info("Calling query as class method")
            return "class"
        else:
            log.info("Calling query as instance method")
            return "instance"


@pytest.mark.remote_data
def test_chunk_read():
    datasize = 50000
    response = urllib.request.urlopen(f'http://httpbin.org/stream-bytes/{datasize}')
    C = chunk_read(response, report_hook=chunk_report)
    assert len(C) == datasize


def test_class_or_instance():
    assert SimpleQueryClass.query() == "class"
    U = SimpleQueryClass()
    assert U.query() == "instance"
    # Indent changes in Python 3.13 thus cannot equate
    # See https://github.com/python/cpython/issues/81283
    assert "docstring" in SimpleQueryClass.query.__doc__


@pytest.mark.parametrize(('coordinates'),
                         [coord.SkyCoord(ra=148, dec=69, unit=(u.deg, u.deg)),
                          ]
                         )
def test_parse_coordinates_1(coordinates):
    c = commons.parse_coordinates(coordinates)
    assert c is not None


@pytest.mark.remote_data
@pytest.mark.parametrize(('coordinates'),
                         ["00h42m44.3s +41d16m9s",
                          "m81"])
def test_parse_coordinates_2(coordinates):
    c = commons.parse_coordinates(coordinates)
    assert c is not None


def test_parse_coordinates_3():
    with pytest.raises(Exception):
        commons.parse_coordinates(9.8 * u.kg)


def test_parse_coordinates_4():
    # Regression test for #1251
    coordinates = "251.51 32.36"
    c = commons.parse_coordinates(coordinates)
    assert c.to_string() == coordinates


def test_parse_coordinates_return_frame():
    # String input should return in icrs frame
    coords = commons.parse_coordinates('266.40498829 -28.93617776')
    assert coords.frame.name == 'icrs'

    # SkyCoord input without return_frame should return in original frame
    galactic = coord.SkyCoord('0 0', unit='deg', frame='galactic')
    coords = commons.parse_coordinates(galactic)
    assert coords.frame.name == 'galactic'

    # Parse a SkyCoord in galactic frame into icrs frame
    galactic = coord.SkyCoord('0 0', unit='deg', frame='galactic')
    icrs = galactic.transform_to('icrs')  # Expected result
    coords = commons.parse_coordinates(galactic, return_frame='icrs')
    assert icrs.ra.deg == coords.ra.deg
    assert icrs.dec.deg == coords.dec.deg
    assert galactic.frame.name == 'galactic'
    assert coords.frame.name == 'icrs'

    # ValueError if transformation fails
    with pytest.raises(ValueError):
        coords = commons.parse_coordinates(galactic, return_frame='invalid')


col_1 = [1, 2, 3]
col_2 = [0, 1, 0, 1, 0, 1]
col_3 = ['v', 'w', 'x', 'y', 'z']
# table t1 with 1 row and 3 cols
t1 = Table([col_1[:1], col_2[:1], col_3[:1]], meta={'name': 't1'})
# table t2 with 3 rows and 1 col
t2 = Table([col_1], meta={'name': 't2'})
# table t3 with 3 cols and 3 rows
t3 = Table([col_1, col_2[:3], col_3[:3]], meta={'name': 't3'})


def test_TableDict():
    in_list = create_in_odict([t1, t2, t3])
    table_list = commons.TableList(in_list)
    repr_str = table_list.__repr__()
    assert repr_str == ("TableList with 3 tables:"
                        "\n\t'0:t1' with 3 column(s) and 1 row(s) "
                        "\n\t'1:t2' with 1 column(s) and 3 row(s) "
                        "\n\t'2:t3' with 3 column(s) and 3 row(s) ")


def test_TableDict_print_table_list(capsys):
    in_list = create_in_odict([t1, t2, t3])
    table_list = commons.TableList(in_list)
    table_list.print_table_list()
    out, err = capsys.readouterr()
    assert out == ("TableList with 3 tables:"
                   "\n\t'0:t1' with 3 column(s) and 1 row(s) "
                   "\n\t'1:t2' with 1 column(s) and 3 row(s) "
                   "\n\t'2:t3' with 3 column(s) and 3 row(s) \n")


def create_in_odict(t_list):
    return OrderedDict([(t.meta['name'], t) for t in t_list])


def test_suppress_vo_warnings(recwarn):
    commons.suppress_vo_warnings()
    votable.exceptions.warn_or_raise(votable.exceptions.W01)
    votable.exceptions.warn_or_raise(votable.exceptions.VOTableChangeWarning)
    votable.exceptions.warn_or_raise(votable.exceptions.VOWarning)
    votable.exceptions.warn_or_raise(votable.exceptions.VOTableSpecWarning)
    with pytest.raises(Exception):
        recwarn.pop(votable.exceptions.VOWarning)


docstr1 = """
        Query the Vizier service for a specific catalog

        Parameters
        ----------
        catalog : str or list, optional
            The catalog(s) that will be retrieved

        Returns
        -------
        response : `~request.response`
            Returned if asynchronous method used
        result : `~astroquery.utils.common.TableList`
            The results in a list of `astropy.table.Table`.
        """

docstr1_out = textwrap.dedent("""
        Queries the service and returns a table object.

        Query the Vizier service for a specific catalog

        Parameters
        ----------
        catalog : str or list, optional
            The catalog(s) that will be retrieved

        Returns
        -------
        table : A `~astropy.table.Table` object.
        """)

docstr2 = """
        Search Vizier for catalogs based on a set of keywords, e.g. author name

        Parameters
        ----------
        keywords : list or string
            List of keywords, or space-separated set of keywords.
            From `Vizier <https://vizier.unistra.fr/doc/asu-summary.htx>`_:
            "names or words of title of catalog. The words are and'ed, i.e.
            only the catalogues characterized by all the words are selected."

        Returns
        -------
        Dictionary of the "Resource" name and the VOTable resource object.
        "Resources" are generally publications; one publication may contain
        many tables.

        Examples
        --------
        >>> from astroquery.vizier import Vizier
        >>> catalog_list = Vizier.find_catalogs('Kang W51')
        >>> print(catalog_list)
        {u'J/ApJ/706/83': <astropy.io.votable.tree.Resource at 0x108d4d490>,
         u'J/ApJS/191/232': <astropy.io.votable.tree.Resource at 0x108d50490>}
        >>> print({k:v.description for k,v in catalog_list.items()})
        {u'J/ApJ/706/83': u'Embedded YSO candidates in W51 (Kang+, 2009)',
         u'J/ApJS/191/232': u'CO survey of W51 molecular cloud (Bieging+, 2010)'}
        """

# note that the blank line between "Queries..." and "Search..." is necessary
# for sphinx parsing of the docs
docstr2_out = textwrap.dedent("""
        Queries the service and returns a dict object.

        Search Vizier for catalogs based on a set of keywords, e.g. author name

        Parameters
        ----------
        keywords : list or string
            List of keywords, or space-separated set of keywords.
            From `Vizier <https://vizier.unistra.fr/doc/asu-summary.htx>`_:
            "names or words of title of catalog. The words are and'ed, i.e.
            only the catalogues characterized by all the words are selected."

        Examples
        --------
        >>> from astroquery.vizier import Vizier
        >>> catalog_list = Vizier.find_catalogs('Kang W51')
        >>> print(catalog_list)
        {u'J/ApJ/706/83': <astropy.io.votable.tree.Resource at 0x108d4d490>,
         u'J/ApJS/191/232': <astropy.io.votable.tree.Resource at 0x108d50490>}
        >>> print({k:v.description for k,v in catalog_list.items()})
        {u'J/ApJ/706/83': u'Embedded YSO candidates in W51 (Kang+, 2009)',
         u'J/ApJS/191/232': u'CO survey of W51 molecular cloud (Bieging+, 2010)'}

        Returns
        -------
        dict : A `dict` object.
        """)


def test_process_async_docs():
    assert async_to_sync_docstr(docstr1) == docstr1_out
    assert async_to_sync_docstr(docstr2, returntype='dict') == docstr2_out


class Dummy:

    def do_nothing_async(self):
        """ docstr """
        pass


def test_async_to_sync(cls=Dummy):
    newcls = async_to_sync(Dummy)
    assert hasattr(newcls, "do_nothing")


docstr3 = """
    Parameters
    ----------
    first_param

    Returns
    -------
    Nothing!

    Examples
    --------
    Nada
"""

docstr3_out = """
    Examples
    --------
    Nada
"""


def test_return_chomper(doc=docstr3, out=docstr3_out):
    assert (remove_sections(doc, sections=['Returns', 'Parameters'])
            == [x.lstrip() for x in out.split('\n')])


def dummyfunc1():
    """
    Returns
    -------
    Nothing!

    Examples
    --------
    Nada
    """
    pass


def dummyfunc2():
    """
    Returns
    -------
    Nothing!
    """
    pass


docstr4 = """
    Blah Blah Blah

    Returns
    -------
    nothing

    Examples
    --------
    no_examples_at_all
"""

docstr4_out1 = """
    Blah Blah Blah

    Returns
    -------
    Nothing!

    Examples
    --------
    Nada
"""

docstr4_out2 = """
    Blah Blah Blah

    Returns
    -------
    Nothing!
"""


@pytest.mark.parametrize("func, out", [(dummyfunc1, docstr4_out1),
                                       (dummyfunc2, docstr4_out2)])
def test_prepend_docstr(func, out, doc=docstr4):
    fn = prepend_docstr_nosections(doc, sections=['Returns', 'Examples'])(func)
    assert fn.__doc__ == textwrap.dedent(out)


@async_to_sync
class DummyQuery:

    @class_or_instance
    def query_async(self, *args, **kwargs):
        """ docstr"""
        if kwargs['get_query_payload']:
            return dict(msg='payload returned')
        return 'needs to be parsed'

    @class_or_instance
    def _parse_result(self, response, verbose=False):
        return response


def test_payload_return(cls=DummyQuery):
    result = DummyQuery.query(get_query_payload=True)
    assert isinstance(result, dict)
    result = DummyQuery.query(get_query_payload=False)
    assert isinstance(result, str)


fitsfilepath = os.path.join(os.path.dirname(__file__),
                            '../../sdss/tests/data/emptyfile.fits')


@pytest.fixture
def patch_getreadablefileobj(request):
    # Monkeypatch hack: ALWAYS treat as a URL
    _is_url = aud._is_url
    is_url = aud.is_url
    aud._is_url = lambda x: True
    aud.is_url = lambda x: True

    _try_url_open = aud._try_url_open
    aud._try_url_open = lambda x, **kwargs: MockRemote(x, **kwargs)

    _urlopen = urllib.request.urlopen
    _urlopener = urllib.request.build_opener
    _urlrequest = urllib.request.Request
    filesize = os.path.getsize(fitsfilepath)

    class MockRemote:
        def __init__(self, fn, *args, **kwargs):
            self.file = open(fn, 'rb')

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            self.close()

        def info(self):
            return {'Content-Length': filesize}

        def read(self, *args):
            return self.file.read(*args)

        def close(self):
            self.file.close()

    def monkey_urlopen(x, *args, **kwargs):
        log.info("Monkeyed URLopen")
        return MockRemote(fitsfilepath, *args, **kwargs)

    def monkey_builder(tlscontext=None):
        mock_opener = type('MockOpener', (object,), {})()
        mock_opener.open = lambda x, **kwargs: MockRemote(fitsfilepath, **kwargs)
        return mock_opener

    def monkey_urlrequest(x, *args, **kwargs):
        # urlrequest allows passing headers; this will just return the URL
        # because we're ignoring headers during mocked actions
        log.info("Monkeyed URLrequest")
        return x

    aud.urllib.request.Request = monkey_urlrequest
    aud.urllib.request.urlopen = monkey_urlopen
    aud.urllib.request.build_opener = monkey_builder
    urllib.request.urlopen = monkey_urlopen
    urllib.request.build_opener = monkey_builder

    def closing():
        aud._is_url = _is_url
        aud.is_url = is_url

        aud._try_url_open = _try_url_open

        urllib.request.urlopen = _urlopen
        aud.urllib.request.urlopen = _urlopen
        urllib.request.build_opener = _urlopener
        aud.urllib.request.build_opener = _urlopener
        aud.urllib.request.Request = _urlrequest

    request.addfinalizer(closing)


def test_filecontainer_save(patch_getreadablefileobj):
    ffile = commons.FileContainer(fitsfilepath, encoding='binary')
    temp_dir = tempfile.mkdtemp()
    empty_temp_file = f"{temp_dir}{os.sep}test_emptyfile.fits"
    ffile.save_fits(empty_temp_file)
    assert os.path.exists(empty_temp_file)


def test_filecontainer_get(patch_getreadablefileobj):
    ffile = commons.FileContainer(fitsfilepath, encoding='binary')
    ff = ffile.get_fits()
    assert isinstance(ff, fits.HDUList)


@pytest.mark.parametrize(('coordinates', 'expected'),
                         [("5h0m0s 0d0m0s", True),
                          ("m1", False)
                          ])
def test_is_coordinate(coordinates, expected):
    out = commons._is_coordinate(coordinates)
    assert out == expected


# ---------------------
# find_fastest_mirror
# ---------------------

class _FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code
        self.ok = status_code < 400
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True


class _FakeGet:
    """Replacement for ``requests.get`` with a per-host outcome."""

    def __init__(self, outcomes):
        self.outcomes = outcomes
        self.calls = []
        self.responses = []

    def __call__(self, url, timeout=None, allow_redirects=None, stream=None):
        host = url.split("//")[1].split("/")[0]
        self.calls.append((url, timeout, stream))
        outcome = self.outcomes[host]
        if isinstance(outcome, Exception):
            raise outcome
        response = _FakeResponse(outcome)
        self.responses.append(response)
        return response


@pytest.fixture
def fake_get(monkeypatch):
    import requests

    def _install(outcomes):
        get = _FakeGet(outcomes)
        monkeypatch.setattr(requests, "get", get)
        return get

    return _install


def test_find_fastest_mirror_picks_lowest_latency(fake_get, monkeypatch):
    import time
    fake_get({"a.org": 200, "b.org": 200, "c.org": 200})
    # each mirror consumes two perf_counter calls: start and stop
    ticks = iter([0, 0.5, 1, 1.1, 2, 2.9])
    monkeypatch.setattr(time, "perf_counter", lambda: next(ticks))
    best, timings = commons.find_fastest_mirror(["a.org", "b.org", "c.org"])
    assert best == "b.org"
    assert timings == pytest.approx({"a.org": 0.5, "b.org": 0.1, "c.org": 0.9})


def test_find_fastest_mirror_skips_failures(fake_get):
    import requests
    fake_get({"a.org": requests.ConnectTimeout(), "b.org": requests.ConnectionError(), "c.org": 200})
    best, timings = commons.find_fastest_mirror(["a.org", "b.org", "c.org"])
    assert best == "c.org"
    assert list(timings) == ["c.org"]


@pytest.mark.parametrize("status", [200, 204])
def test_find_fastest_mirror_2xx_is_up(fake_get, status):
    fake_get({"a.org": status})
    assert commons.find_fastest_mirror(["a.org"])[0] == "a.org"


@pytest.mark.parametrize("status", [400, 403, 404, 405, 500, 502, 503])
def test_find_fastest_mirror_error_status_is_down(fake_get, status):
    fake_get({"a.org": status, "b.org": 200})
    best, timings = commons.find_fastest_mirror(["a.org", "b.org"])
    assert best == "b.org"
    assert list(timings) == ["b.org"]


def test_find_fastest_mirror_404_everywhere(fake_get):
    fake_get({"a.org": 404, "b.org": 404})
    with pytest.raises(RuntimeError, match=r"a\.org.*HTTP 404.*b\.org.*HTTP 404"):
        commons.find_fastest_mirror(["a.org", "b.org"])


def test_find_fastest_mirror_none_respond(fake_get):
    import requests
    fake_get({"a.org": requests.ConnectTimeout(), "b.org": 502})
    with pytest.raises(RuntimeError, match=r"a\.org.*ConnectTimeout.*b\.org.*HTTP 502"):
        commons.find_fastest_mirror(["a.org", "b.org"], timeout=0.5)


def test_find_fastest_mirror_url_and_timeout(fake_get):
    get = fake_get({"a.org": 200})
    commons.find_fastest_mirror(["a.org"], path="/some/path", timeout=0.25)
    # streamed so that only the headers are fetched, and the connection is released
    assert get.calls == [("https://a.org/some/path", 0.25, True)]
    assert all(response.closed for response in get.responses)


@pytest.mark.parametrize(
    ('headers', 'expected'),
    [
        (None, None),
        ({}, None),
        ({'Content-Type': 'application/fits'}, None),
        ({'Content-Disposition': 'attachment; filename="file.fits"'}, 'file.fits'),
        ({'Content-Disposition': "attachment; filename=file.fits"}, 'file.fits'),
        ({'Content-Disposition': "inline; filename=file.fits; size=12"}, 'file.fits'),
        ({'Content-Disposition': 'attachment; filename="/path/to/file.fits"'}, 'file.fits'),
        ({'Content-Disposition': "attachment; filename*=UTF-8''file%20name.fits"},
         'file name.fits'),
        ({'Content-Disposition':
          'attachment; filename="fallback.fits"; '
          "filename*=UTF-8''preferred.fits"},
         'preferred.fits'),
        ({'content-disposition': 'attachment; filename="case.fits"'}, 'case.fits'),
    ],
)
def test_filename_from_headers(headers, expected):
    assert commons.filename_from_headers(headers) == expected
