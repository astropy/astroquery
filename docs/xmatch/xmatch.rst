.. _astroquery_xmatch:

************************************
xMatch Queries (`astroquery.xmatch`)
************************************

The xMatch service is a remote service to cross-identify sources between remote datasets
(VizieR tables or the SIMBAD database) or user-uploaded tables. It is provided by
the Strasbourg Astronomical Data Centre (CDS) and is accessible at
`cdsxmatch.cds.unistra.fr <http://cdsxmatch.cds.unistra.fr/xmatch>`_.

This module allows to perform cross-matching queries programmatically.

Key features
============

- Cross-match any two catalogs, whether they are remote VizieR tables, the SIMBAD
  database, tables accessed by URL, or locally uploaded CSV/VOTable data.
- Specify a maximum separation distance for matching (up to 180 arcseconds).
- Restrict the cross-match to a specific region of the sky using a
  `~regions.CircleSkyRegion`.

Getting started: local table versus online catalog
==================================================

The simplest use case is to cross-match a local list of coordinates against a
remote VizieR catalog.

First of all, a new CSV file is created which stores a list of coordinates. It
has the following content::

    ra,dec
    267.22029,-20.35869
    274.83971,-25.42714
    275.92229,-30.36572
    283.26621,-8.70756
    306.01575,33.86756
    322.493,12.16703

.. testsetup::

   >>> with open('pos_list.csv', 'w') as f:    # doctest: +IGNORE_OUTPUT
   ...    f.write("""ra,dec
   ... 267.22029,-20.35869
   ... 274.83971,-25.42714
   ... 275.92229,-30.36572
   ... 283.26621,-8.70756
   ... 306.01575,33.86756
   ... 322.493,12.16703""")

Next, the xMatch service will be used to find cross matches between the
uploaded file and a VizieR catalogue.  The parameters ``cat1`` and ``cat2``
define the catalogues where one of them may point to a local file (in this
example, the CSV file is stored in
``'pos_list.csv'``). ``max_distance`` denotes the maximum distance in
arcsec to look for counterparts; it is used here to limit the number of rows
in the resulting table for demonstration purposes.  Finally, ``colRa1`` and
``colDec1`` are used to denote the column names in the input file.

.. doctest-remote-data::

    >>> from astropy import units as u
    >>> from astroquery.xmatch import XMatch
    >>> from astropy.table import Table
    >>> input_table = Table.read('pos_list.csv')
    >>> table = XMatch.query(cat1=input_table,
    ...                      cat2='vizier:II/246/out',
    ...                      max_distance=5 * u.arcsec, colRA1='ra',
    ...                      colDec1='dec')
    >>> type(table)
    <class 'astropy.table.table.Table'>
    >>> print(table)
    angDist      ra       dec         2MASS       ... Qfl Rfl  X   MeasureJD
     arcsec                                       ...                  d
    -------- --------- --------- ---------------- ... --- --- --- ------------
    1.352044 267.22029 -20.35869 17485281-2021323 ... EEU 226   2 2450950.8609
    1.578188 267.22029 -20.35869 17485288-2021328 ... UUB 662   2 2450950.8609
    3.699368 267.22029 -20.35869 17485264-2021294 ... UUB 662   2 2450950.8609
    3.822922 267.22029 -20.35869 17485299-2021279 ... EBA 222   2 2450950.8609
    4.576677 267.22029 -20.35869 17485255-2021326 ... CEU 226   2 2450950.8609
    0.219609 274.83971 -25.42714 18192154-2525377 ... AAA 211   0 2451407.5033
    1.633225 275.92229 -30.36572 18234133-3021582 ... EEE 222   2 2451021.7212
    0.536998 283.26621  -8.70756 18530390-0842276 ... AAA 222   0 2451301.7945
    1.178542 306.01575  33.86756 20240382+3352021 ... AAA 222   0 2450948.9708
    0.853178   322.493  12.16703 21295836+1210007 ... EEA 222   0 2451080.6935
     4.50395   322.493  12.16703 21295861+1210023 ... EEE 222   0 2451080.6935

.. Note::
    
    The smaller the table you upload, the more efficient the service will be. A good
    practice is to only send coordinates and a column with a unique identifier
    (name, index, ...). You can use `astropy.table.join` afterwards to add the other
    columns back into the result.

.. testcleanup::

    >>> from astroquery.utils import cleanup_saved_downloads
    >>> cleanup_saved_downloads(['pos_list.csv'])


Cross-matching two remote catalogs
==================================

You can also cross-match two catalogs available on the xMatch server. This is useful
when you want to find counterparts between two published catalogs without uploading
any data.

.. attention::
    For efficient cross matches, give the smallest catalog first.

For example, to cross-match objects from SIMBAD against a VizieR catalog (here we use
`Botinelli1982 <https://ui.adsabs.harvard.edu/abs/1982A%26A...113...61B/abstract>`_`):

.. doctest-remote-data::

    >>> from astroquery.xmatch import XMatch
    >>> from astropy import units as u
    >>> galaxies = XMatch.query("J/A+A/113/61/table2", "simbad",
    ...                         max_distance=0.5 * u.arcsec)
    >>> galaxies[["angDist", "Name", "TType", "main_id", "main_type"]]
    <Table length=292>
    angDist     Name    TType    main_id      main_type  
     arcsec                                              
    float64    object   int16     str47         str24    
    -------- ---------- ----- ------------- -------------
    0.191689      N  95     5     NGC    95 GtowardsGroup
    0.000122      N  99     6     NGC    99 AGN_Candidate
    0.000122      N 100     6     NGC   100 LowSurfBrghtG
    0.000144      N 145     8     NGC   145 AGN_Candidate
    0.362445      N 150     3     NGC   150      Seyfert1
    0.105903      N 173     4     NGC   173 GtowardsGroup
    0.224388      N 180     4     NGC   180 GtowardsGroup
    0.418905      N 210     3     NGC   210       GinPair
    0.219482      N 214     5     NGC   214           AGN
         ...        ...   ...           ...           ...
    0.077244 A 949+4305     3      Z 210-44 GtowardsGroup
    0.281558 A1113-3341     3 MCG-06-25-014     EmissionG
    0.221779 A1144-0334     3 Z 1144.0-0333 GtowardsGroup
     0.00012 A1308+0340     5  Anon 1308+03        Galaxy
       8e-05 A1930+5400     3       Z 281-5 AGN_Candidate
    0.000108 A2148+2537     3      Z 472-11 AGN_Candidate
    0.217099 A2255+0202     5      Z 379-18 AGN_Candidate
      0.0002 A2339-0356     5 MCG-01-60-021         LINER
      0.0002 A2346+0552     6      Z 407-60 AGN_Candidate

Where ``main_id`` and ``main_type`` come from SIMBAD whereas ``Name`` and ``TType`` are
from ``J/A+A/113/61/table2``. The ``angDist`` column gives the angular separation in
arcseconds for each match.

You can also cross-match two VizieR catalogs the same way.

Cross-matching within a cone
============================

By default, the cross-match is performed over the entire sky. You can restrict
the search to a specific region using a `~regions.CircleSkyRegion`.

.. doctest-remote-data::

    >>> from astroquery.xmatch import XMatch
    >>> from astropy import units as u
    >>> from astropy.coordinates import SkyCoord
    >>> from regions import CircleSkyRegion
    >>> cone = CircleSkyRegion(center=SkyCoord(151, 41, unit='deg'), radius=1 * u.deg)
    >>> xmm_gaia = XMatch.query("vizier:IX/69/xmm4d13s", "vizier:I/355/gaiadr3",
    ...                         max_distance=10 * u.arcsec, area=cone)
    >>> xmm_gaia
    <Table length=39>
    angDist    _RAJ2000     _DEJ2000  ... e_RAJ2000 e_DEJ2000 RADEcorJ2000
     arcsec      deg          deg     ...                                 
    float64    float64      float64   ...  float64   float64    float32   
    -------- ------------ ----------- ... --------- --------- ------------
    8.282669    150.90452   41.319865 ...  4.580532  4.721523       -0.396
    0.371464 150.91265111 41.05432111 ...  2.229908  1.992949      -0.2926
    0.215899 150.91371194 41.11654111 ...  6.703976   6.71981      -0.3722
    2.265754   150.937095 41.13189306 ...  1.530797  2.057768      -0.5439
    8.960007 150.94378889 41.21832389 ...  9.169159  9.140651      -0.2631
    0.866335 151.02587889    41.22702 ...  0.613997  0.687156      -0.4317
     0.22403 151.05968694    41.21645 ...  0.219008  0.266165      -0.4802
    0.924352   151.079235 41.01651611 ...   0.95221  1.047486       -0.377
    1.117561   151.087945 41.37568694 ...  2.011891  2.623526       -0.554
         ...          ...         ... ...       ...       ...          ...
    2.686228 151.28811889 41.08369889 ...  10.79548 13.560867      -0.6202
    8.723627 151.30419194 41.10153194 ...  0.576412   0.66799      -0.5192
    1.030814   151.314995   41.101265 ... 10.960217 10.727648      -0.5465
    1.457369 151.33178889 40.99019111 ... 10.829047 12.624804      -0.5997
    8.036585 151.33259806   41.354725 ...  4.991966  5.145141       -0.514
    0.036457    151.34985   41.129405 ...  2.444388  2.753207      -0.5348
    0.482557 151.35823806 41.28168111 ... 17.368293 19.535739      -0.5009
    1.596392 151.35828111 41.34595194 ...   9.10509  9.954281      -0.5383
    0.799178 151.47447611 41.24368389 ...   4.08245  4.270582       -0.554

Troubleshooting
===============

403 Forbidden
-------------

If you are getting a 403 Forbidden error, then your IP address has been banned from
xMatch's server. This means that you sent too many cross-matching jobs in parallel to
the service, blocking other astronomers. Please contact the CDS team at
cds-question[at]unistra.fr to find a solution.

Out of date results
-------------------

If you are repeatedly getting failed queries, or bad/out-of-date results, or the error
message states that a table very recently added in VizieR is not available, try
clearing your cache:

.. code-block:: python

    >>> from astroquery.xmatch import XMatch
    >>> XMatch.clear_cache()

If this function is unavailable, upgrade your version of astroquery. 
The ``clear_cache`` function was introduced in version 0.4.7.dev8479.

    
Reference/API
=============

.. automodapi:: astroquery.xmatch
    :no-inheritance-diagram:


.. _xMatch: https://cdsxmatch.cds.unistra.fr/xmatch/doc/
