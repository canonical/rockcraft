.. meta::
    :description: Reference documentation for the FastAPI framework extension, which configures FastAPI in a rock and populates it with FastAPI dependencies such as Uvicorn.

.. _reference-fastapi-framework:

FastAPI framework
=================

The FastAPI extension streamlines the process of building FastAPI application
rocks.

It facilitates the installation of FastAPI application dependencies, including
Uvicorn, inside the rock. Additionally, it transfers your project files to
``/app`` within the rock.
By default, the system foundation, or base, is set as ``bare`` to generate a
lightweight image.

.. note::
    The FastAPI extension is compatible with the ``bare``, ``ubuntu@24.04``
    and ``ubuntu@26.04`` bases. Support for Ubuntu 26.04 LTS is experimental.

    Part names added by the extension vary by Ubuntu version. On Ubuntu 24.04 LTS,
    write ``extension/part``. On Ubuntu 26.04 LTS, write
    ``extension.part``. For rocks with ``base: bare``, follow the convention
    for the configured ``build-base``.

Use the extension
-----------------

Declare the extension in ``rockcraft.yaml``:

.. code-block:: yaml
   :caption: rockcraft.yaml

   extensions:
     - fastapi-framework

You can generate this project file by running ``rockcraft init --profile fastapi-framework``
in the application's directory. To inspect the parts, services, and other configuration
contributed by the extension, run ``rockcraft expand-extensions`` in the same directory as the
``rockcraft.yaml`` file.

The collapsible block below is the complete project file that
``rockcraft init --profile fastapi-framework``
generates. Rockcraft replaces ``{{name}}`` with the project name and ``{{versioned_url}}``
with the address of this documentation.

.. dropdown:: Complete rockcraft.yaml

   .. literalinclude:: ../../../rockcraft/templates/fastapi-framework/rockcraft.yaml.j2
      :caption: rockcraft.yaml
      :language: yaml+jinja

.. _reference-fastapi-framework-project-requirements:

Project requirements
--------------------

There are 2 requirements to be able to use the ``fastapi-framework`` extension:

1. There must be a ``requirements.txt`` file in the root of the project with
   ``fastapi`` or ``starlette`` declared as a dependency. On Ubuntu 26.04 LTS,
   you can use a :ref:`uv project <reference-fastapi-framework-uv>` instead.
2. The project must include an
   `Asynchronous Server Gateway Interface (ASGI) <https://asgi.readthedocs.io/en/latest/>`__ app
   in a variable called ``app`` in one of the following files relative to the project
   root (in order of precedence):

   * ``app.py``
   * ``main.py``
   * ``__init__.py``, ``app.py`` or ``main.py`` within the ``app`` or ``src``
     directory or within a directory with the name of the rock as declared in
     the project file, with any ``-`` replaced by ``_``.

.. _reference-fastapi-framework-uv:

uv projects
-----------

.. tab-set::

    .. tab-item:: Ubuntu 24.04 LTS
        :sync: base-24

        The extension doesn't support uv projects on this base. It builds the
        application with the Python plugin and installs dependencies from
        ``requirements.txt``.

    .. tab-item:: Ubuntu 26.04 LTS
        :sync: base-26-plus

        If both a ``uv.lock`` and a ``pyproject.toml`` file are present in the
        project root, the extension builds the application with the :doc:`uv
        plugin </reference/plugins/uv_plugin>` instead of the Python plugin. It
        installs dependencies from the lockfile with ``uv sync``. Uvicorn is
        injected after the build step regardless of the lockfile contents. In
        this case, a ``requirements.txt`` file is not required.

        The uv plugin requires both files, meaning the application will fail to
        pack if ``uv.lock`` is present but ``pyproject.toml`` is missing. If
        ``uv.lock`` is absent, the extension builds with the Python plugin and
        still requires ``requirements.txt``; a ``pyproject.toml`` file alone is
        not enough.

.. _reference-fastapi-framework-stage-packages:

App dependencies
----------------

The ``stage-packages`` key specifies all additional dependencies. If the FastAPI app
has its own special dependencies, this key must declare them.

The following example specifies the ``libpq-dev`` package. For rocks built
on the ``bare`` base, list slices instead. Instead of ``libpq-dev``, for example, you'd
list ``libpq5_libs``.

.. tab-set::

    .. tab-item:: Ubuntu 24.04 LTS
        :sync: base-24

        .. code-block:: yaml
          :caption: rockcraft.yaml

          parts:
            fastapi-framework/dependencies:
              stage-packages:
                # list required packages or slices for your FastAPI application below.
                - libpq-dev

    .. tab-item:: Ubuntu 26.04 LTS
        :sync: base-26-plus

        .. code-block:: yaml
          :caption: rockcraft.yaml

          parts:
            fastapi-framework.dependencies:
              stage-packages:
                # list required packages or slices for your FastAPI application below.
                - libpq-dev

.. _reference-fastapi-framework-prime:

Included or excluded files
--------------------------

Some files, if they exist, are included by default in the rock. These include:
``migrate``, ``migrate.sh``, ``migrate.py``, ``static``, ``templates``, and the
file or directory that contains the ASGI app: ``app.py``, ``main.py``, ``app``,
``src``, or ``<rock name>``. The extension includes the ASGI app only if you did
not set a custom ``command`` for the ``fastapi`` service. Any other file or
directory, such as an additional Python module that your app imports, isn't
included unless you list it in ``prime``. If none of these exist and ``prime``
isn't set, the whole project is included, except ``node_modules``, ``.git``,
``.yarn`` and ``*.rock``.

The ``prime`` key specifies the files to be included or excluded from
the rock upon ``rockcraft pack``, following the ``app/<filename>`` notation. For
example:

.. tab-set::

    .. tab-item:: Ubuntu 24.04 LTS
        :sync: base-24

        .. code-block:: yaml
          :caption: rockcraft.yaml

          parts:
            fastapi-framework/install-app:
              prime:
                - app/.env
                - app/app.py
                - app/webapp
                - app/templates
                - app/static

    .. tab-item:: Ubuntu 26.04 LTS
        :sync: base-26-plus

        .. code-block:: yaml
          :caption: rockcraft.yaml

          parts:
            fastapi-framework.install-app:
              prime:
                - app/.env
                - app/app.py
                - app/webapp
                - app/templates
                - app/static

The ``prime`` key supports glob patterns to define the list of files. See :ref:`filesets_explanation`
for the various ways you can specify files in your rock.

Adding the ``prime`` key to the project file overrides the default files to be included.
Files are excluded from the rock by defining ``prime`` and omitting the file to
be excluded.

Useful links
------------

:ref:`tutorial-build-a-rock-for-a-fastapi-app`
