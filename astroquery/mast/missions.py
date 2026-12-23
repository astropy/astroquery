# Licensed under a 3-clause BSD style license - see LICENSE.rst
"""
MAST Missions
=================

This module contains methods for searching MAST missions.
"""

import difflib
import importlib
import json
import re
import warnings
from collections.abc import Iterable
from json import JSONDecodeError
from io import BytesIO
from pathlib import Path
from urllib.parse import quote, urlsplit

import astropy.units as u
import numpy as np
import requests
from astropy.coordinates import Angle, BaseCoordinateFrame, SkyCoord
from astropy.io import fits
from astropy.table import Column, Row, Table, vstack
from astropy.utils.decorators import deprecated, deprecated_renamed_argument
from requests import HTTPError, RequestException

from astroquery import log
from astroquery.exceptions import (
    AuthenticationWarning,
    InputWarning,
    InvalidQueryError,
    MaxResultsWarning,
    NoResultsWarning,
)
from astroquery.mast import utils
from astroquery.mast.core import MastQueryWithLogin
from astroquery.utils import async_to_sync, commons
from astroquery.utils.class_or_instance import class_or_instance

from . import conf

try:
    from fsspec.asyn import sync as fsspec_sync
    from fsspec.implementations.http import HTTPFile, HTTPFileSystem, HTTPStreamFile

    # Custom HTTP file and filesystem classes that automatically refresh the URL if it has expired.
    class _RefreshingHTTPFile(HTTPFile):
        async def _refresh_url(self):
            # Refresh the URL for the HTTP request if it has expired or is invalid.
            async with self.session.get(
                self.fs.gateway_url,
                headers=self.fs.gateway_headers,
                allow_redirects=False,
            ) as response:
                response.raise_for_status()
                refreshed_url = response.headers.get("Location")

            if not refreshed_url:
                raise RuntimeError("The MAST response did not include a Location header.")

            self.url = refreshed_url

        async def _async_fetch_range_with_refresh(self, start, end):
            # Attempt to fetch the specified byte range, refreshing the URL if necessary.
            try:
                return await super().async_fetch_range(start, end)
            except Exception as exc:
                status = getattr(exc, "status", None)
                if status not in {400, 403}:
                    raise

                # If an HTTP error occurs due to an expired or invalid URL, refresh the URL and retry.
                log.info("Refreshing URL due to HTTP status %s", status)
                await self._refresh_url()
                return await super().async_fetch_range(start, end)

        def _fetch_range(self, start, end):
            # Synchronously fetch the specified byte range, using the async method with URL refresh.
            return fsspec_sync(
                self.loop,
                self._async_fetch_range_with_refresh,
                start,
                end,
            )

    class _RefreshingHTTPFileSystem(HTTPFileSystem):
        def __init__(self, gateway_url, gateway_headers=None, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.gateway_url = gateway_url
            self.gateway_headers = gateway_headers or {}

        def _open(self, path, mode="rb", block_size=None, autocommit=None, cache_type=None,
                  cache_options=None, size=None, **kwargs):
            # Open the file using the refreshing HTTP file system.
            if mode != "rb":
                raise NotImplementedError("Only read-binary mode is supported.")

            block_size = block_size if block_size is not None else self.block_size
            file_kwargs = self.kwargs.copy()
            file_kwargs["asynchronous"] = self.asynchronous
            file_kwargs.update(kwargs)

            info = {}
            size = size or info.update(self.info(path, **kwargs)) or info["size"]
            session = fsspec_sync(self.loop, self.set_session)

            if block_size and size and info.get("partial", True):
                return _RefreshingHTTPFile(
                    self,
                    path,
                    session=session,
                    block_size=block_size,
                    mode=mode,
                    size=size,
                    cache_type=cache_type or self.cache_type,
                    cache_options=cache_options or self.cache_options,
                    loop=self.loop,
                    **file_kwargs,
                )

            return HTTPStreamFile(
                self,
                path,
                mode=mode,
                loop=self.loop,
                session=session,
                **file_kwargs,
            )

    HAS_FSSPEC = True
except ImportError:
    HAS_FSSPEC = False

try:
    import asdf
    HAS_ASDF = True
except ImportError:
    HAS_ASDF = False

# Optional dependency import for parquet file handling
if importlib.util.find_spec("pyarrow") is not None:
    HAS_PYARROW = True
else:
    HAS_PYARROW = False

# Optional dependency import for parquet file handling
if importlib.util.find_spec("pandas") is not None:
    HAS_PANDAS = True
else:
    HAS_PANDAS = False


__all__ = ['MastMissionsClass', 'MastMissions']


def _open_refreshing_generic(download_url, headers):
    """
    Shared logic for opening files from S3 URL that requires refreshing via the HTTP gateway.

    Parameters
    ----------
    download_url : str
        The URL to download file from.
    headers : dict
        The headers to include in the HTTP request.

    Returns
    -------
    FS file object
        The opened file object from the S3 URL.
    """
    # Perform an initial request to get the S3 URL for file
    response = requests.get(
        download_url,
        headers=headers,
        allow_redirects=False,
    )
    response.raise_for_status()
    s3_url = response.headers["Location"]

    # Open the file using the refreshing HTTP file system
    fs = _RefreshingHTTPFileSystem(
        gateway_url=download_url,
        gateway_headers=headers,
        block_size=1 * 1024 * 1024,
        cache_type="bytes",
    )
    return fs.open(s3_url, "rb")


def _open_refreshing_asdf(download_url, headers, **kwargs):
    """
    Open an ASDF file from an S3 URL that requires refreshing via the HTTP gateway.

    Parameters
    ----------
    download_url : str
        The URL to download the ASDF file from.
    headers : dict
        The headers to include in the HTTP request.
    **kwargs : dict
        Additional keyword arguments to pass to `asdf.open`.

    Returns
    -------
    asdf.AsdfFile
        The opened ASDF file.
    """
    # Open the ASDF file using the refreshing HTTP file system
    file_object = _open_refreshing_generic(download_url, headers)
    return asdf.open(file_object, **kwargs)


def _open_refreshing_parquet(download_url, headers, **kwargs):
    """
    Open a parquet file from an S3 URL that requires refreshing via the HTTP gateway.

    Parameters
    ----------
    download_url : str
        The URL to download the ASDF file from.
    headers : dict
        The headers to include in the HTTP request.
    **kwargs : dict
        Additional keyword arguments to pass to `astropy.table.Table.read`.

    Returns
    -------
    astropy.table.Table
        The opened parquet file as an astropy Table
    """
    # Open the parquet file using the refreshing HTTP file system
    file_object = _open_refreshing_generic(download_url, headers)
    return Table.read(file_object, **kwargs)


@async_to_sync
class MastMissionsClass(MastQueryWithLogin):
    """
    MastMissions search class.
    Class that allows direct programmatic access to retrieve metadata via the MAST search API for a given mission.
    """

    # Static class variables
    _search = 'search'
    _list_products = 'post_list_products'

    # Workaround so that observation_id is returned in ULLYSES queries that do not specify columns
    _default_ullyses_cols = ['target_name_ullyses', 'target_classification', 'targ_ra', 'targ_dec', 'host_galaxy_name',
                             'spectral_type', 'bmv0_mag', 'u_mag', 'b_mag', 'v_mag', 'gaia_g_mean_mag', 'star_mass',
                             'instrument', 'grating', 'filter', 'observation_id']

    # Maximum supported query radius
    _max_query_radius = 30 * u.arcmin

    # Maximum number of input targets accepted in a single query
    _max_input_targets = 100

    def __init__(self, *, mission='hst', mast_token=None):
        super().__init__(mast_token=mast_token)

        self.dataset_kwds = {  # column keywords corresponding to dataset ID
            'hst': 'sci_data_set_name',
            'jwst': 'fileSetName',
            'roman': 'fileSetName',
            'roman_wfi': 'fileSetName',
            'roman_cgi': 'fileSetName',
            'roman_spectra': 'fileSetName',
            'classy': 'Target',
            'ullyses': 'observation_id',
            'iue': 'iue_data_id',
            'hsla': 'dataSetName',
            'tess': 'fileSetName',
            'multi_mission': 'obs_id'
        }

        # Service attributes
        self.service = self._search  # current API service
        self.service_dict = {self._search: {'path': self._search},
                             self._list_products: {'path': self._list_products}}
        self._available_missions = None  # Lazy loading of available missions from MAST Search API

        # Search attributes
        self._search_option_fields = ['limit', 'offset', 'sort_by', 'search_key', 'sort_desc', 'select_cols',
                                      'skip_count', 'user_fields']
        self.mission = mission  # current mission
        self.limit = 5000  # maximum number of results
        self.columns = dict()  # columns configuration for each mission

    @property
    def mission(self):
        return self._mission

    @mission.setter
    def mission(self, value):
        # Setter that updates the service parameters if the mission is changed
        self._mission = value.lower()  # case-insensitive
        self._service_api_connection.set_service_params(self.service_dict, f'search/{self.mission}')

    @property
    def available_missions(self):
        """Return a list of available missions in the MAST Search API."""
        if self._available_missions is None:
            self._available_missions = self.get_available_missions()
        return self._available_missions

    def get_available_missions(self):
        """
        Return a list of available missions in the MAST Search API.

        Returns
        -------
        missions : list
            List of available missions in MAST Search API.
        """
        if self._available_missions is not None:
            return self._available_missions

        missions = []
        html = utils._simple_request(f"{self._service_api_connection.MISSIONS_URL}docs").text

        for match in re.findall(r'[\w/\.-]+openapi[\w/\.-]*\.json', html):
            if match.startswith("/"):
                continue

            mission = re.search(r'(.+?)_api_openapi\.json$', match).group(1)
            if mission:
                missions.append(mission)

        return missions

    def _verify_mission(self, mission):
        """
        Verify that the specified mission is available in the MAST Search API.

        Parameters
        ----------
        mission : str
            The mission to verify.

        Raises
        ------
        InvalidQueryError
            If the specified mission is not available in the MAST Search API.
        """
        if mission not in self.available_missions:
            closest = difflib.get_close_matches(mission, self.available_missions, n=1)
            suggestion = f" Did you mean '{closest[0]}'? " if closest else ""
            raise InvalidQueryError(
                f"Mission '{mission}' is not available in the MAST Search API.{suggestion} "
                f"Available missions are: {', '.join(self.available_missions)}."
            )

    def _extract_products(self, response):
        """
        Extract products from the response of a `~requests.Response` object.

        Parameters
        ----------
        response : `~requests.Response`
            The response object containing the products data.

        Returns
        -------
        list
            A list of products extracted from the response.
        """
        combined = []
        for resp in response:
            products = resp.json().get('products', [])
            # Flatten if nested
            if products and isinstance(products[0], list):
                products = products[0]
            combined.extend(products)
        return combined

    def _parse_result(self, response, *, verbose=False):  # Used by the async_to_sync decorator functionality
        """
        Parse the results of a `~requests.Response` objects and return an `~astropy.table.Table` of results.

        Parameters
        ----------
        response : `~requests.Response`
            `~requests.Response` objects.
        verbose : bool
            (presently does nothing - there is no output with verbose set to
            True or False)
            Default False. Setting to True provides more extensive output.

        Returns
        -------
        response : `~astropy.table.Table`
        """

        if self.service == self._search:
            results = self._service_api_connection._parse_result(response, verbose, data_key='results')

            # If returning a count_only response, return the count as an integer
            if isinstance(results, int):
                return results

            # Add column descriptions to column metadata
            column_list = self.get_column_list()
            for col in results.columns:
                if col in column_list['name']:
                    description = column_list[column_list['name'] == col]['description'].value[0]
                    results[col].meta = {'description': str(description)}

            # Add search parameters to table metadata
            result_json = response.json()
            search_params = result_json.get('search_params', {})
            results.meta['search_params'] = search_params

            # Warn if maximum results are returned
            if len(results) >= self.limit:
                warnings.warn("Maximum results returned, may not include all matching datasets.",
                              MaxResultsWarning)
            return results

        elif self.service == self._list_products:
            products = self._extract_products(response)
            return Table(products)

    def _validate_criteria(self, **criteria):
        """
        Check that criteria keyword arguments are valid column names for the mission.
        Raises InvalidQueryError if a criteria argument is invalid.

        Parameters
        ----------
        **criteria
            Keyword arguments representing criteria filters to apply.

        Raises
        -------
        InvalidQueryError
            If a keyword does not match any valid column names, an error is raised that suggests the closest
            matching column name, if available.
        """
        # Ensure that self.columns is populated
        self.get_column_list()

        # Check each criteria argument for validity
        valid_cols = list(self.columns[self.mission]['name']) + self._search_option_fields
        for kwd in criteria.keys():
            if kwd == "pass_id" and "pass_id" not in valid_cols and "pass" in valid_cols:
                # Special case where the actual column name is "pass", but that's a reserved keyword in Python
                # We allow "pass_id" as an alias
                kwd = "pass"
            col = next((name for name in valid_cols if name == kwd), None)
            if not col:
                closest_match = difflib.get_close_matches(kwd, valid_cols, n=1)
                error_msg = (
                    f"Filter '{kwd}' does not exist. Did you mean '{closest_match[0]}'?"
                    if closest_match
                    else f"Filter '{kwd}' does not exist."
                )
                raise InvalidQueryError(error_msg)

    def _build_params_from_criteria(self, params, **criteria):
        """
        Build the parameters for the API request based on the provided criteria.

        Parameters
        ----------
        params : dict
            Dictionary to store the parameters for the API request.
        **criteria
            Keyword arguments representing criteria filters to apply.
        """
        # Add each criterion to the params dictionary
        params['conditions'] = []
        for prop, value in criteria.items():
            if prop not in self._search_option_fields:
                if isinstance(value, list):
                    # Convert to comma-separated string if passed as a list
                    value = ','.join(str(item) for item in value)
                params['conditions'].append({prop: value})
            else:
                if prop == 'sort_by' and isinstance(value, str):
                    # Convert to list if passed as a string
                    value = [value]
                if prop == 'sort_desc' and isinstance(value, bool):
                    # Convert to list if passed as a boolean
                    value = [value]
                params[prop] = value

    def _parse_select_cols(self, select_cols):
        """
        Parse the select_cols parameter to ensure it is in the correct format.

        Parameters
        ----------
        select_cols : iterable or str or None
            The select_cols parameter to parse.

        Returns
        -------
        list
            A list of column names to select.

        Raises
        ------
        InvalidQueryError
            If select_cols is not an iterable of strings, a comma-separated string, 'all', or '*'.
            If any individual column name is not a string.
        """
        if select_cols is None:
            if self.mission == 'ullyses':
                select_cols = self._default_ullyses_cols
            return select_cols

        # Handle special string cases first
        all_columns = self.get_column_list()['name'].value.tolist()
        if isinstance(select_cols, str):
            if (select_cols.lower() == 'all' or select_cols == '*'):
                return all_columns
            # Comma-separated string
            select_cols = select_cols.split(',')

        # Handle an iterable
        elif isinstance(select_cols, Iterable):
            # Convert to list so we can iterate multiple times safely
            select_cols = list(select_cols)

        else:
            raise InvalidQueryError(
                "`select_cols` must be an iterable of column names, a comma-separated string, "
                "'all', or '*'."
            )

        # Validate the column names
        valid_select_cols = []
        for col in select_cols:
            if not isinstance(col, str):
                raise InvalidQueryError(
                    "`select_cols` must contain only strings (column names)."
                )
            col = col.strip()
            if col not in all_columns:
                closest_match = difflib.get_close_matches(col, all_columns, n=1)
                suggestion = f' Did you mean "{closest_match[0]}"?' if closest_match else ''
                warnings.warn(f"Column '{col}' not found.{suggestion}", InputWarning)
            else:
                valid_select_cols.append(col)

        # Dataset ID column should always be returned
        dataset_col = self.dataset_kwds.get(self.mission, None)
        if dataset_col and dataset_col not in valid_select_cols:
            valid_select_cols.append(dataset_col)
        return valid_select_cols

    def _parse_multiple_targets(self, *, coordinates=None, object_names=None, resolver=None):
        """
        Parse coordinate and object-name targets into a list of API target strings.

        Parameters
        ----------
        coordinates : str, iterable of str, or `~astropy.coordinates` object, optional
            Coordinate target(s). Can be a single coordinate string/object, a comma-separated
            coordinate string, an iterable of coordinate strings/objects, or a vector
            `~astropy.coordinates.SkyCoord`.
        object_names : str or iterable of str, optional
            Object-name target(s). Can be a single object name string, a comma-separated
            object-name string, or an iterable of object-name strings.
        resolver : str, optional
            The resolver to use when resolving named targets into coordinates.

        Returns
        -------
        list of str
            A list of target strings in "ra dec" format for the API.
        """
        def _as_list(values):
            """Normalize the input values into a list of strings or coordinate objects."""
            if values is None:
                items = []
            elif isinstance(values, str):
                items = [item.strip() for item in values.split(',') if item.strip()]
            elif isinstance(values, Iterable) and not isinstance(values, (SkyCoord, BaseCoordinateFrame)):
                items = list(values)
            else:
                items = [values]

            return [item.strip() if isinstance(item, str) else item for item in items]

        def _is_legacy_ra_dec_pair(items):
            """Detect ['ra', 'dec'] passed as one coordinate split on comma."""
            if len(items) != 2 or not all(isinstance(item, str) for item in items):
                return False

            try:
                float(items[0])
                float(items[1])
                return True
            except ValueError:
                return False

        coordinate_items = _as_list(coordinates)
        object_name_items = _as_list(object_names)

        # Backward compatibility for historical single-coordinate input like:
        # coordinates="10.5, -20.1"
        if _is_legacy_ra_dec_pair(coordinate_items):
            coordinate_items = [f"{coordinate_items[0]} {coordinate_items[1]}"]

        total_targets = len(coordinate_items) + len(object_name_items)

        if total_targets == 0:
            raise InvalidQueryError('No targets were provided.')

        if total_targets > self._max_input_targets:
            raise InvalidQueryError(
                f'Too many input targets provided. Maximum supported is {self._max_input_targets}, '
                f'got {total_targets}.'
            )

        targets = []

        # Parse coordinate targets
        for coord in coordinate_items:
            sc = commons.parse_coordinates(coord, return_frame='icrs')
            # If input is a vector SkyCoord, iterate through each coordinate
            if isinstance(sc, SkyCoord) and sc.isscalar is False:
                for ra, dec in zip(sc.ra.deg, sc.dec.deg):
                    targets.append(f"{ra} {dec}")
            else:
                targets.append(f"{sc.ra.deg} {sc.dec.deg}")

        # Parse object name targets
        if object_names:
            resolved = utils.resolve_object(object_name_items, resolver=resolver)
            for name in object_name_items:
                sc = resolved if isinstance(resolved, SkyCoord) else resolved.get(name)
                if sc:
                    targets.append(f"{sc.ra.deg} {sc.dec.deg}")

        return targets

    @class_or_instance
    @deprecated_renamed_argument('objectname', 'object_names', since='0.4.12')
    def query_criteria_async(self, *, coordinates=None, object_names=None, radius=3*u.arcmin,
                             limit=5000, offset=0, select_cols=None, resolver=None, count_only=False, **criteria):
        """
        Given a set of search criteria, returns a list of mission metadata.

        Parameters
        ----------
        coordinates : str, iterable of str, or `~astropy.coordinates` object
            Coordinate target(s) around which to search. Can be specified as:
            - A single coordinate string or `~astropy.coordinates.SkyCoord` object
            - A comma-separated string of coordinates (e.g., "10.0 20.0, 15.0 25.0")
            - An iterable of coordinate strings or coordinate objects
        object_names : str or iterable of str, optional
            Object name target(s) around which to search. Can be specified as:
            - A single object name string
            - A comma-separated string of object names (e.g., "M31, M51, NGC 1234")
            - An iterable of object name strings
            If both ``coordinates`` and ``object_names`` are provided, they are combined.
        radius : str or `~astropy.units.Quantity` object
            Default is 3 arcminutes. The radius around the coordinates to search within.
            The string must be parsable by `~astropy.coordinates.Angle`. The
            appropriate `~astropy.units.Quantity` object from `~astropy.units` may also be used.
            The maximum supported query radius is 30 arcminutes.
        limit : int
            Default is 5000. The maximum number of dataset IDs in the results.
        offset : int
            Default is 0. The number of records you wish to skip before selecting records.
        select_cols: iterable or str or None, optional
            Default is None. Names of columns that will be included in the result table.
            If None, a default set of columns will be returned.
            Can either be an iterable of column names, a comma-separated string of column names,
            or 'all'/'*' to return all available columns.
        resolver : str, optional
            Default is None. The resolver to use when resolving a named target into coordinates. Valid options are
            "SIMBAD" and "NED". If not specified, the default resolver order will be used. Please see the
            `STScI Archive Name Translation Application (SANTA) <https://mastresolver.stsci.edu/Santa-war/>`__
            for more information. Default is None.
        count_only : bool, optional
            Default is False. If True, only the count of matching datasets will be returned.
        **criteria
            Criteria to apply. Valid criteria include coordinates, object_names, radius (as in
            `~astroquery.mast.missions.MastMissionsClass.query_region` and
            `~astroquery.mast.missions.MastMissionsClass.query_object` functions),
            and all fields listed in the column documentation for the mission being queried.
            List of all valid fields that can be used to match results on criteria can be retrieved by calling
            `~astroquery.mast.missions.MastMissionsClass.get_column_list` function.
            To filter by multiple values for a single column, pass in a list of values or
            a comma-separated string of values. For the Roman mission, you can also use the special "pass_id"
            keyword as an alias for the "pass" column, which is a reserved keyword in Python.

        Returns
        -------
        response : list of `~requests.Response`

        Raises
        ------
        InvalidQueryError
            If the query radius is larger than the limit (30 arcminutes).
        """

        self.limit = limit
        self.service = self._search

        # Check that criteria arguments are valid
        self._validate_criteria(**criteria)

        # Build query
        params = {"limit": self.limit, "offset": offset, "select_cols": self._parse_select_cols(select_cols)}

        # Parse target information if coordinates or object names are provided
        if coordinates is not None or object_names is not None:
            target_strings = self._parse_multiple_targets(coordinates=coordinates,
                                                          object_names=object_names,
                                                          resolver=resolver)

            # if radius is just a number we assume degrees
            radius = Angle(radius, u.arcmin)

            if radius > self._max_query_radius:
                raise InvalidQueryError(
                    f"Query radius too large. Must be ≤{self._max_query_radius}, got {radius}."
                )

            params["target"] = target_strings
            params["radius"] = radius.arcsec
            params["radius_units"] = 'arcseconds'

        if count_only:
            params["count_only"] = True
        else:
            params["skip_count"] = True

        self._build_params_from_criteria(params, **criteria)

        return self._service_api_connection.missions_request_async(self.service, params)

    @class_or_instance
    def query_region_async(self, coordinates, *, radius=3*u.arcmin, limit=5000, offset=0,
                           select_cols=None, count_only=False, **criteria):
        """
        Given a sky position (or positions) and radius, returns a list of matching dataset IDs.

        Parameters
        ----------
        coordinates : str, iterable of str, or `~astropy.coordinates` object
            The target(s) around which to search. Can be specified as:
            - A single coordinate string or `~astropy.coordinates.SkyCoord` object
            - A comma-separated string of coordinates (e.g., "10.0 20.0, 15.0 25.0")
            - An iterable of coordinate strings or `~astropy.coordinates` objects
        radius : str or `~astropy.units.Quantity` object
            Default is 3 arcminutes. The radius around the coordinates to search within.
            The string must be parsable by `~astropy.coordinates.Angle`. The
            appropriate `~astropy.units.Quantity` object from `~astropy.units` may also be used.
            The maximum supported query radius is 30 arcminutes.
        limit : int
            Default is 5000. The maximum number of dataset IDs in the results.
        offset : int
            Default is 0. The number of records you wish to skip before selecting records.
        select_cols: iterable or str or None, optional
            Default is None. Names of columns that will be included in the result table.
            If None, a default set of columns will be returned.
            Can either be an iterable of column names, a comma-separated string of column names,
            or 'all'/'*' to return all available columns.
        count_only : bool, optional
            Default is False. If True, only the count of matching datasets will be returned.
        **criteria
            Other mission-specific criteria arguments.
            All valid filters can be found using `~astroquery.mast.missions.MastMissionsClass.get_column_list`
            function.
            For example, one can specify the output columns(select_cols) or use other filters(conditions).
            To filter by multiple values for a single column, pass in a list of values or
            a comma-separated string of values. For the Roman mission, you can also use the special "pass_id"
            keyword as an alias for the "pass" column, which is a reserved keyword in Python.

        Returns
        -------
        response : list of `~requests.Response`

        Raises
        ------
        InvalidQueryError
            If the query radius is larger than the limit (30 arcminutes).
        """
        return self.query_criteria_async(coordinates=coordinates,
                                         radius=radius,
                                         limit=limit,
                                         offset=offset,
                                         select_cols=select_cols,
                                         count_only=count_only,
                                         **criteria)

    @class_or_instance
    @deprecated_renamed_argument('objectname', 'object_names', since='0.4.12')
    def query_object_async(self, object_names, *, radius=3*u.arcmin, limit=5000, offset=0,
                           select_cols=None, resolver=None, count_only=False, **criteria):
        """
        Given an object name (or names), returns a list of matching rows.

        Parameters
        ----------
        object_names : str or iterable of str, optional
            Object name target(s) around which to search. Can be specified as:
            - A single object name string
            - A comma-separated string of object names (e.g., "M31, M51, NGC 1234")
            - An iterable of object name strings
            If both ``coordinates`` and ``object_names`` are provided, they are combined.
        radius : str or `~astropy.units.Quantity` object, optional
            Default is 3 arcminutes. The radius around the coordinates to search within.
            The string must be parsable by `~astropy.coordinates.Angle`. The
            appropriate `~astropy.units.Quantity` object from `~astropy.units` may also be used.
        limit : int
            Default is 5000. The maximum number of dataset IDs in the results.
        offset : int
            Default is 0. The number of records you wish to skip before selecting records.
        select_cols: iterable or str or None, optional
            Default is None. Names of columns that will be included in the result table.
            If None, a default set of columns will be returned.
            Can either be an iterable of column names, a comma-separated string of column names,
            or 'all'/'*' to return all available columns.
        resolver : str, optional
            Default is None. The resolver to use when resolving a named target into coordinates. Valid options are
            "SIMBAD" and "NED". If not specified, the default resolver order will be used. Please see the
            `STScI Archive Name Translation Application (SANTA) <https://mastresolver.stsci.edu/Santa-war/>`__
            for more information. Default is None.
        count_only : bool, optional
            Default is False. If True, only the count of matching datasets will be returned.
        **criteria
            Other mission-specific criteria arguments.
            All valid filters can be found using `~astroquery.mast.missions.MastMissionsClass.get_column_list`
            function.
            For example, one can specify the output columns(select_cols) or use other filters(conditions).
            To filter by multiple values for a single column, pass in a list of values or
            a comma-separated string of values. For the Roman mission, you can also use the special "pass_id"
            keyword as an alias for the "pass" column, which is a reserved keyword in Python.

        Returns
        -------
        response : list of `~requests.Response`
        """
        return self.query_criteria_async(object_names=object_names,
                                         radius=radius,
                                         limit=limit,
                                         offset=offset,
                                         select_cols=select_cols,
                                         resolver=resolver,
                                         count_only=count_only,
                                         **criteria)

    @class_or_instance
    def get_product_list_async(self, datasets, *, batch_size=1000):
        """
        Given a dataset ID or list of dataset IDs, returns a list of associated data products.

        To return unique data products, use ``MastMissions.get_unique_product_list``.

        Parameters
        ----------
        datasets : str, list, `~astropy.table.Row`, `~astropy.table.Column`, `~astropy.table.Table`
            Row/Table of MastMissions query results (e.g. output from `query_object`)
            or single/list of dataset ID(s).
        batch_size : int, optional
            Default 1000. Number of dataset IDs to include in each batch request to the server.
            If you experience timeouts or connection errors, consider lowering this value.

        Returns
        -------
        response : list of `~requests.Response`
        """

        self.service = self._list_products

        if isinstance(datasets, Table) or isinstance(datasets, Row):
            dataset_kwd = self.get_dataset_kwd()
            if not dataset_kwd:
                raise InvalidQueryError(f'Dataset keyword not found for mission "{self.mission}". Please input '
                                        'dataset IDs as a string, list of strings, or `~astropy.table.Column`.')

        # Extract dataset IDs based on input type and mission
        if isinstance(datasets, Table):
            datasets = datasets[dataset_kwd].tolist()
        elif isinstance(datasets, Row):
            datasets = [datasets[dataset_kwd]]
        elif isinstance(datasets, Column):
            datasets = datasets.tolist()
        elif isinstance(datasets, str):
            datasets = [datasets]
        elif not isinstance(datasets, list):
            raise TypeError('Unsupported data type for `datasets`. Expected string, '
                            'list of strings, Astropy Row, Astropy Column, or Astropy Table.')

        # Filter out empty strings from IDs
        datasets = [item.strip() for item in datasets if item and item.strip()]
        if not datasets:
            raise InvalidQueryError("Dataset list is empty, no associated products.")

        # Filter out duplicates
        datasets = list(set(datasets))

        results = utils._batched_request(
            datasets,
            params={},
            max_batch=batch_size,
            param_key="dataset_ids",
            request_func=lambda p: self._service_api_connection.missions_request_async(self.service, p),
            extract_func=lambda r: [r],  # missions_request_async already returns one result
            desc=f"Fetching products for {len(datasets)} unique datasets"
        )

        # Return a list of responses
        return results

    def get_unique_product_list(self, datasets, *, batch_size=1000):
        """
        Given a dataset ID or list of dataset IDs, returns a list of associated data products with unique
        filenames.

        Parameters
        ----------
        datasets : str, list, `~astropy.table.Row`, `~astropy.table.Column`, `~astropy.table.Table`
            Row/Table of MastMissions query results (e.g. output from `query_object`)
            or single/list of dataset ID(s).
        batch_size : int, optional
            Default 1000. Number of dataset IDs to include in each batch request to the server.
            If you experience timeouts or connection errors, consider lowering this value.

        Returns
        -------
        unique_products : `~astropy.table.Table`
            Table containing products with unique URIs.
        """
        products = self.get_product_list(datasets, batch_size=batch_size)
        unique_products = utils.remove_duplicate_products(products, 'filename')
        if len(unique_products) < len(products):
            log.info("To return all products, use `MastMissions.get_product_list`")
        return unique_products

    def filter_products(self, products, *, extension=None, **filters):
        """
        Filters an `~astropy.table.Table` of mission data products based on given filters.

        Parameters
        ----------
        products : `~astropy.table.Table`
            Table containing data products to be filtered.
        extension : string or array, optional
            Default is None. Filters by file extension(s), matching any specified extensions.
        **filters :
            Column-based filters to apply to the products table.

            Each keyword corresponds to a column name in the table, with the argument being one or more
            acceptable values for that column. AND logic is applied between filters.

            Within each column's filter set:

            - Positive (non-negated) values are combined with OR logic.
            - Any negated values (prefixed with "!") are combined with AND logic against the ORed positives.
              This results in: (NOT any_negatives) AND (any_positives)
              Examples:
              ``file_suffix=['A', 'B', '!C']`` → (file_suffix != C) AND (file_suffix == A OR file_suffix == B)
              ``size=['!14400', '<20000']`` → (size != 14400) AND (size < 20000)

            String filters are case-insensitive and support shell-style wildcards: ``*``, ``?``, and
            character ranges such as ``[0-9]``. ``%`` is also accepted as an alias for ``*``.
            Wildcards can be used with negated values as well.

            For columns with numeric data types (int or float), filter values can be expressed
            in several ways:

            - A single number: ``size=100``
            - A range in the form "start..end": ``size="100..1000"``
            - A comparison operator followed by a number: ``size=">=1000"``
            - A list of expressions (OR logic): ``size=[100, "500..1000", ">=1500"]``

        Returns
        -------
        response : `~astropy.table.Table`
            Filtered Table of data products.
        """

        # Start with a mask of True for all entries
        filter_mask = np.full(len(products), True, dtype=bool)

        # Filter by file extension, if provided
        if extension:
            ext_mask = utils.apply_extension_filter(products, extension, 'filename')
            filter_mask &= ext_mask

        # Apply column-based filters
        col_mask = utils.apply_column_filters(products, filters)
        filter_mask &= col_mask

        return products[filter_mask]

    def _get_download_url(self, uri, mission=None):
        """
        Construct the full download URL for a given data URI based on the mission.

        Parameters
        ----------
        uri : str
            The product filename or URI for which to construct the download URL.
        mission : str, optional
            The mission to which the file belongs. If not provided, the current value of the ``mission`` attribute
            will be used.

        Returns
        -------
        url : str
            The full URL download path.
        """
        current_mission = mission.lower() if mission else self.mission

        if current_mission in ['hst', 'jwst', 'roman', 'roman_wfi', 'roman_spectra', 'roman_cgi', 'tess', 'hsla']:
            # Certain missions have a dedicated endpoint for retrieving products
            base_url = (f"{self._service_api_connection.MISSIONS_DOWNLOAD_URL}{current_mission}"
                        "/api/v0.1/retrieve_product")
            keyword = 'product_name'
        else:
            # HLSPs use MAST download URL
            base_url = self._service_api_connection.MAST_DOWNLOAD_URL
            keyword = 'uri'
            # These files require a MAST URI and not just a filename
            if not uri.startswith('mast'):
                raise InvalidQueryError(f'For mission "{current_mission}", a full MAST URI is required '
                                        f'for downloading. Got "{uri}".')

        return base_url + f'?{keyword}=' + quote(uri, safe='')

    def _warn_no_auth(self, download_url):
        """
        Warn the user that they are not authenticated to download the file, and provide guidance on how to authenticate.

        Parameters
        ----------
        download_url : str
            The URL that the user attempted to download from, which requires authentication.
        """
        no_auth_msg = f'You are not authorized to access {download_url}.'
        if self._authenticated:
            no_auth_msg += ('\nYou do not have access to this data, or your authentication '
                            'token may be expired. You can generate a new token at '
                            'https://auth.mast.stsci.edu/token?suggested_name=Astroquery&'
                            'suggested_scope=mast:exclusive_access')
        else:
            no_auth_msg += ('\nPlease authenticate yourself using the `~astroquery.mast.MastMissions.login` '
                            'function or initialize `~astroquery.mast.MastMissions` with an authentication '
                            'token.')
        warnings.warn(no_auth_msg, AuthenticationWarning)

    def download_file(self, uri, *, local_path=None, cache=True, mission=None, verbose=True):
        """
        Downloads a single file based on the data URI.

        Parameters
        ----------
        uri : str
            The product filename or URI to be downloaded.
        local_path : str
            Directory or filename to which the file will be downloaded.  Defaults to current working directory.
        cache : bool
            Default is True. If file is found on disk, it will not be downloaded again.
        mission : str, optional
            The mission to which the file belongs. If not provided, the current value of the ``mission`` attribute
            will be used.
        verbose : bool, optional
            Default is True. Whether to show download progress in the console.

        Returns
        -------
        status: str
            Download status message.  Either COMPLETE, SKIPPED, or ERROR.
        msg : str
            An error status message, if any.
        url : str
            The full URL download path.
        """
        # Construct the full data URL based on mission
        download_url = self._get_download_url(uri, mission=mission)

        # Determine local file path. Use current directory as default.
        filename = Path(uri).name
        local_path = Path(local_path or filename)
        if not local_path.suffix:  # Append filename if local path is directory
            local_path = local_path / filename
            local_path.parent.mkdir(parents=True, exist_ok=True)

        status = 'COMPLETE'
        msg = None
        url = None

        try:
            # Attempt file download
            self._download_file(download_url, local_path, cache=cache, verbose=verbose)

            # Check if file exists
            if not local_path.is_file() and status != 'SKIPPED':
                status = 'ERROR'
                msg = 'File was not downloaded'
                url = download_url

        except HTTPError as err:
            if err.response.status_code == 401:
                self._warn_no_auth(download_url)
            status = 'ERROR'
            msg = f'HTTPError: {err}'
            url = download_url

        return status, msg, url

    def _download_files(self, products, base_dir, *, flat=False, cache=True, verbose=True):
        """
        Downloads files listed in an `~astropy.table.Table` of data products to a specified directory.

        Parameters
        ----------
        products : `~astropy.table.Table`
            Table containing products to be downloaded.
        base_dir : str
            Directory in which files will be downloaded.
        flat : bool
            Default is False.  If True, all files are downloaded directly to `base_dir`, and no subdirectories
            will be created.
        cache : bool
            Default is True. If file is found on disk, it will not be downloaded again.
        verbose : bool, optional
            Default is True. Whether to show download progress in the console.

        Returns
        -------
        response : `~astropy.table.Table`
            Table containing download results for each data product file.
        """
        manifest_entries = []
        base_dir = Path(base_dir)

        for data_product in products:
            col_names = data_product.colnames
            # Determine local path for each file
            filename = data_product['filename']
            uri = data_product['uri'] if 'uri' in col_names else filename
            dataset = None
            if 'dataset' in col_names:
                dataset = data_product['dataset']
            elif 'fileset' in col_names:
                dataset = data_product['fileset']
            if not dataset and not flat:
                raise InvalidQueryError('Data product is missing "dataset" or "fileset" field required for '
                                        'constructing local download path. Specify `flat=True` to avoid this '
                                        'requirement.')

            # If the products are a subscription JSON, they should include a mission field
            mission = data_product['mission'].lower() if 'mission' in col_names else self.mission

            # Create the local file path
            local_path = base_dir if flat else base_dir / 'mastDownload' / mission / dataset
            local_path.mkdir(parents=True, exist_ok=True)
            local_file_path = local_path / Path(filename).name

            # Download files and record status
            status, msg, url = self.download_file(uri,
                                                  local_path=local_file_path,
                                                  cache=cache,
                                                  mission=mission,
                                                  verbose=verbose)
            manifest_entries.append([local_file_path, status, msg, url])

        # Return manifest as Astropy Table
        manifest = Table(rows=manifest_entries, names=('Local Path', 'Status', 'Message', 'URL'))
        return manifest

    def download_products(self, products, *, download_dir=None, flat=False,
                          cache=True, extension=None, verbose=True, **filters):
        """
        Download specified data products.

        Parameters
        ----------
        products : str, list of str, `~astropy.table.Table`, or list of dict
            Either a single or list of dataset IDs (e.g., as input for `get_product_list`),
            a Table of products (e.g., as output from `get_product_list`), or a JSON file or data from
            the MAST subscription service containing product information.
        download_dir : str or Path, optional
            Directory for file downloads.  Defaults to current directory.
        flat : bool, optional
            Default is False. If False, puts files into the standard
            directory structure of "mastDownload/<mission>/<dataset ID>/".
            If True, places files directly in ``download_dir`` without subdirectories.
        cache : bool, optional
            Default is True. If file is found on disc, it will not be downloaded again.
        extension : string or list, optional
            Default is None. Filter by file extension.
        verbose : bool, optional
            Default is True. Whether to show download progress in the console.
        **filters :
            Column-based filters to be applied.
            Each keyword corresponds to a column name in the table, with the argument being one or more
            acceptable values for that column. AND logic is applied between filters, OR logic within
            each filter set.
            For example: type="science", extension=["fits","jpg"]

        Returns
        -------
        manifest : `~astropy.table.Table`
            A table manifest showing downloaded file locations and statuses.
        """
        if not products:
            raise InvalidQueryError('No products specified for download.')

        # Ensure `products` is a Table, collecting products if necessary
        if (isinstance(products, str) and products.endswith('.json')) or isinstance(products, Path):
            # Products coming from local JSON filepath from subscription service
            try:
                with open(products) as f:
                    json_data = json.load(f)
            except JSONDecodeError as ex:
                raise InvalidQueryError(f'Failed to decode JSON file at {products}: {ex}')

            if not isinstance(json_data, (list, tuple)):
                raise InvalidQueryError(f'Expected a list of product rows in JSON file at {products}.')
            products = Table(rows=json_data)
        elif isinstance(products, (list)) and all(isinstance(prod, dict) for prod in products):
            # Products coming from JSON data from subscription service
            products = Table(rows=products)
        elif isinstance(products, (str, list)):
            # Products given as dataset ID(s)
            products = [products] if isinstance(products, str) else products
            products = vstack([self.get_product_list(oid) for oid in products])
        elif isinstance(products, Row):
            # Single row of products
            products = Table(products, masked=True)

        # Apply filters
        products = self.filter_products(products, extension=extension, **filters)

        # Remove duplicates
        products = utils.remove_duplicate_products(products, 'filename')

        if not len(products):
            warnings.warn("No products to download after applying filters.", NoResultsWarning)
            return

        # Set up base directory for downloads
        download_dir = Path(download_dir or '.')

        # Download files
        manifest = self._download_files(products,
                                        base_dir=download_dir,
                                        flat=flat,
                                        cache=cache,
                                        verbose=verbose)

        return manifest

    def get_product(self, uri, *, mission=None, **kwargs):
        """
        Reads a data product file directly from a URI or a `~astropy.table.Row` into an appropriate
        in-memory object based on file type. Supported file types are FITS, ASDF, ECSV, and parquet.

        FITS files are opened with `~astropy.io.fits.open` and are downloaded and cached on disk. ASDF files
        are opened directly from the URIs using `~fsspec.open` and `~asdf.open`, without being
        downloaded to disk. ECSV and parquet products are streamed into a `~astropy.Table.Table` without
        writing to a local file.

        Parameters
        ----------
        uri : str, `~astropy.table.Row`
            The product filename or URI to be read. If a `~astropy.table.Row` is provided, it should contain
            a column named 'uri' with the product URI.
        mission : str, optional
            The mission to which the file belongs. If not provided, the current value of the ``mission`` attribute
            will be used.
        **kwargs
            Additional keyword arguments to be passed to the file reading function (e.g., `~astropy.io.fits.open`,
            `~asdf.open`, or `~astropy.table.Table.read`).

        Returns
        -------
        result : `astropy.io.fits.HDUList`, `~asdf.AsdfFile`, or `~astropy.table.Table`
            The contents of the specified data product file. Data type depends on the file format.
            FITS files are returned as a `astropy.io.fits.HDUList`.
            ASDF files are returned as an `~asdf.AsdfFile` object.
            ECSV and parquet are returned as a `~astropy.table.Table`.
        """
        if isinstance(uri, Table.Row):
            if 'uri' not in uri.colnames:
                raise ValueError("The provided Row does not contain a 'uri' column.")
            uri = uri['uri']

        # Construct the full data URL based on mission
        download_url = self._get_download_url(uri, mission=mission)

        try:
            msg_tmpl_import_error = ('The "{package}" package is required to read {prodtype} '
                                     'products directly from a URI. '
                                     'Please install it with `pip install {package}` or install astroquery '
                                     'with optional dependencies using `pip install astroquery[all]`.')
            if uri.endswith((".fits", ".fits.gz")):
                mission = mission.lower() if mission else self.mission
                if mission in ["roman", "roman_wfi", "roman_cgi", "roman_spectra"]:
                    headers = {}
                    if self._authenticated:
                        headers["Authorization"] = f"token {self._auth_obj.session.cookies['mast_token']}"
                    return fits.open(_open_refreshing_generic(download_url, headers), **kwargs)
                return fits.open(download_url, **kwargs)
            elif uri.endswith(".asdf"):
                if not HAS_FSSPEC:
                    raise ImportError(msg_tmpl_import_error.format(package="fsspec", prodtype="ASDF"))
                if not HAS_ASDF:
                    raise ImportError(msg_tmpl_import_error.format(package="asdf", prodtype="ASDF"))
                for package in ["gwcs", "lz4", "roman_datamodels"]:
                    if importlib.util.find_spec(package) is None:
                        warnings.warn(f'The "{package}" package is encouraged when reading ASDF files from the '
                                      'Roman Space Telescope mission. Please install it with `pip install {package}` ',
                                      ImportWarning)

                headers = {}
                if self._authenticated:
                    headers["Authorization"] = f"token {self._auth_obj.session.cookies['mast_token']}"
                return _open_refreshing_asdf(download_url, headers, **kwargs)
            elif uri.endswith(".ecsv"):
                headers = {}
                if self._authenticated:
                    headers["Authorization"] = f"token {self._auth_obj.session.cookies['mast_token']}"
                with utils._simple_request(download_url, headers=headers, stream=True) as response:
                    if hasattr(response.raw, "decode_content"):
                        response.raw.decode_content = True
                    return Table.read(BytesIO(response.content), format="ascii.ecsv", **kwargs)
            elif uri.endswith(".parquet"):
                if not HAS_FSSPEC:
                    raise ImportError(msg_tmpl_import_error.format(package="fsspec", prodtype="parquet"))
                if not HAS_PYARROW:
                    raise ImportError(msg_tmpl_import_error.format(package="pyarrow", prodtype="parquet"))
                if not HAS_PANDAS:
                    raise ImportError(msg_tmpl_import_error.format(package="pandas", prodtype="parquet"))

                headers = {}
                if self._authenticated:
                    headers["Authorization"] = f"token {self._auth_obj.session.cookies['mast_token']}"
                return _open_refreshing_parquet(download_url, headers, **kwargs)
            else:
                raise InvalidQueryError(f"Unsupported file type for reading: {uri}. "
                                        "Supported types are .fits, .asdf, .ecsv, and .parquet.")
        except HTTPError as err:
            if err.response.status_code == 401:
                self._warn_no_auth(download_url)
            raise

    @deprecated(since="v0.4.12", alternative="get_product")
    def read_product(self, uri, *, mission=None, **kwargs):
        """
        Deprecated. Use `get_product` instead.
        """
        return self.get_product(uri, mission=mission, **kwargs)

    def get_cloud_uri_map(self, products=None, *, include_bucket=None, full_url=None, extension=None,
                          filter_products={}, mission=None, verbose=True):
        """
        Given an `~astropy.table.Table` of data products or query criteria and filter parameters,
        returns the associated cloud data URIs.

        Parameters
        ----------
        products : `~astropy.table.Table`, list
            Table containing products or list of MAST URIs to be converted into cloud data uris.
            If provided, this will supercede page_size, page, or any keyword arguments passed in as criteria.
        include_bucket : bool, optional
            Include the bucket in cloud URIs. If False, return paths relative to the bucket.
            When omitted, defaults to False for full URLs and True otherwise.
            Cannot be True when full_url is True.
        full_url : bool, optional
            Return an HTTP-fetchable URL instead of a cloud URI. When both full_url and
            include_bucket are omitted, defaults to True for Roman and False for other missions.
            Specifying include_bucket without full_url selects a cloud URI or relative path.
        extension : string or array, optional
            Default None. Option to filter by file extension.
        filter_products : dict, optional
            Filters to be applied to data products.  Valid filters are all products fields listed
            `here <https://masttest.stsci.edu/api/v0/_productsfields.html>`__.
            The column name as a string is the key. The corresponding value is one
            or more acceptable values for that parameter.
            Filter behavior is AND between the filters and OR within a filter set.
            For example: {"productType": "SCIENCE", "extension"=["fits","jpg"]}
        mission : str, optional
            The mission to which the data products belong. If not provided, the current value
            of the ``mission`` attribute will be used.
        verbose : bool, optional
            Default True. Whether to issue warnings if a product cannot be found in the cloud.

        Returns
        -------
        map : dict
            Dictionary mapping the original data product URIs to their corresponding cloud URIs.
            Roman full URLs are presigned, expire, and should be treated as secrets.
            Roman cloud URIs and relative paths do not include authentication and may require
            separate AWS credentials.
        """
        mission = mission.lower() if mission else self.mission
        self._verify_mission(mission)

        is_roman = mission in ['roman', 'roman_wfi', 'roman_spectra', 'roman_cgi']
        if full_url is None:
            full_url = is_roman and include_bucket is None
        if include_bucket is None:
            include_bucket = not full_url
        if include_bucket and full_url:
            raise InvalidQueryError('include_bucket must be set to False when full_url is True.')

        if isinstance(products, Table):
            # Filter product list
            products = self.filter_products(products, extension=extension, **filter_products)
            data_uris = products['uri']
        elif isinstance(products, Row):
            data_uris = [products['uri']]
        else:  # data_products is not a Table or Row, assume it is a string or list of URIs
            # Warn if trying to supply filters
            if filter_products or extension:
                warnings.warn('Filtering is not supported when providing a list of MAST URIs. '
                              'To apply filters, please provide query criteria or a table of data products '
                              'as returned by `Observations.get_product_list`', InputWarning)

            if isinstance(products, str):
                data_uris = [products]
            else:
                data_uris = products

        if data_uris is None or not len(data_uris):
            warnings.warn('No matching products to fetch associated cloud URIs.', NoResultsWarning)
            return

        # Remove duplicate products
        data_uris = utils.remove_duplicate_products(data_uris, 'dataURI')

        uri_map = {}
        if is_roman:
            for uri in data_uris:
                # Get the presigned S3 URL for the Roman data product
                try:
                    s3_url = self._get_roman_cloud_location(self._get_download_url(uri, mission))
                except HTTPError as e:
                    warnings.warn(f"Failed to get Roman cloud location for {uri}: {e}", NoResultsWarning)
                    s3_url = None

                if full_url or s3_url is None:
                    cloud_uri = s3_url
                else:
                    parsed_url = urlsplit(s3_url)
                    host = parsed_url.hostname or ''
                    path = parsed_url.path.lstrip('/')
                    if '.s3' in host:
                        bucket = host.split('.s3', 1)[0]
                    elif host == 's3.amazonaws.com' or host.startswith('s3.'):
                        bucket, _, path = path.partition('/')
                    else:
                        raise InvalidQueryError("Unable to determine S3 bucket from URL")

                    cloud_uri = f"s3://{bucket}/{path}" if include_bucket else path

                uri_map[str(uri)] = cloud_uri

            return uri_map
        else:
            normalized_uris = [f"mast:{mission.upper()}/product/{str(uri).split('/')[-1]}"
                               for uri in data_uris]
            from astroquery.mast import Observations
            normalized_uri_map = Observations.get_cloud_uris(
                normalized_uris,
                include_bucket=include_bucket,
                full_url=full_url,
                return_uri_map=True,
                verbose=verbose,
            )
            return {str(uri): normalized_uri_map.get(normalized_uri)
                    for uri, normalized_uri in zip(data_uris, normalized_uris)}

    def _get_roman_cloud_location(self, download_url):
        """
        Retrieves the cloud location for a Roman data product given its download URL.

        Parameters
        ----------
        download_url : str
            The download URL for the Roman data product.

        Returns
        -------
        str
            The cloud location URL for the Roman data product.
        """
        # Make an authenticated request to get the presigned S3 URL for the ASDF file
        headers = {}
        if self._authenticated:
            headers["Authorization"] = f"token {self._auth_obj.session.cookies['mast_token']}"

        resp = self._session.request("get", download_url, headers=headers, allow_redirects=False)
        resp.raise_for_status()

        return resp.headers.get("Location")

    @class_or_instance
    def get_column_list(self):
        """
        For a mission, return a list of all searchable columns and their descriptions

        Returns
        -------
        response : `~astropy.table.Table` that contains columns names, types, and descriptions
        """
        if not self.columns.get(self.mission):
            try:
                # Send server request to get column list for current mission
                params = {'mission': self.mission}
                resp = utils._simple_request(f'{conf.server}/search/util/api/v0.1/column_list', params)

                # Parse JSON and extract necessary info
                results = resp.json()
                rows = [
                    (result['column_name'], result['qual_type'], result['description'])
                    for result in results
                ]

                # Create Table with parsed data
                col_table = Table(rows=rows, names=('name', 'data_type', 'description'))
                self.columns[self.mission] = col_table
            except JSONDecodeError as ex:
                raise JSONDecodeError(f'Failed to decode JSON response while attempting to get column list'
                                      f' for mission {self.mission}: {ex}')
            except RequestException as ex:
                raise ConnectionError(f'Failed to connect to the server while attempting to get column list'
                                      f' for mission {self.mission}: {ex}')
            except KeyError as ex:
                raise KeyError(f'Expected key not found in response data while attempting to get column list'
                               f' for mission {self.mission}: {ex}')
            except Exception as ex:
                raise RuntimeError(f'An unexpected error occurred while attempting to get column list'
                                   f' for mission {self.mission}: {ex}')

        return self.columns[self.mission]

    def get_dataset_kwd(self):
        """
        Return the Dataset ID keyword for the selected mission. If the keyword is unknown, returns None.

        Returns
        -------
        keyword : str or None
            Dataset ID keyword or None if unknown.
        """
        if self.mission not in self.dataset_kwds:
            log.warning('The mission "%s" does not have a known dataset ID keyword.', self.mission)
            return None

        return self.dataset_kwds[self.mission]


MastMissions = MastMissionsClass()
