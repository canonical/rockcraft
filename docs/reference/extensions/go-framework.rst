.. meta::
    :description: Reference documentation for the Go framework extension, which configures Go in a rock and compiles and installs the Go binary.

.. _reference-go-framework:

Go framework
============

The Go extension streamlines the process of building Go application
rocks.

The extension builds and copies the Go binary file to the rock.
By default, the system foundation, or base, is set as ``bare`` to generate a
lightweight image.

.. note::
    The Go extension is compatible with the ``bare``, ``ubuntu@24.04`` and
    ``ubuntu@26.04`` bases. Support for Ubuntu 26.04 LTS is experimental.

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
     - go-framework

You can generate this project file by running ``rockcraft init --profile go-framework``
in the application's directory. To inspect the parts, services, and other configuration
contributed by the extension, run ``rockcraft expand-extensions`` in the same directory as the
``rockcraft.yaml`` file.

The collapsible block below is the complete project file that
``rockcraft init --profile go-framework``
generates. Rockcraft replaces ``{{name}}`` with the project name, ``{{snake_name}}`` with the
project name in lowercase with underscores instead of hyphens, and
``{{versioned_url}}`` with the address of this documentation.

.. dropdown:: Complete rockcraft.yaml

   .. literalinclude:: ../../../rockcraft/templates/go-framework/rockcraft.yaml.j2
      :caption: rockcraft.yaml
      :language: yaml+jinja

.. _reference-go-framework-project-requirements:

Project requirements
--------------------

To use the ``go-framework`` extension, there must be a ``go.mod`` file
in the root directory of the project.

.. _reference-go-framework-stage:

Included or excluded files
--------------------------

Some files, if they exist in the project root, are included by
default in the rock in the ``/app`` directory.  These include:
``migrate``, ``migrate.sh``, ``templates/`` and ``static/``.

The ``stage`` key of the generated assets part
specifies the files to be included or excluded from
the rock upon ``rockcraft pack``, following the ``app/<filename>`` notation. For
example:

.. tab-set::

    .. tab-item:: Ubuntu 24.04 LTS
        :sync: base-24

        .. code-block:: yaml
          :caption: rockcraft.yaml

          parts:
            go-framework/assets:
              stage:
                - app/migrate
                - app/migrate.sh
                - app/static
                - app/another_file_or_directory

    .. tab-item:: Ubuntu 26.04 LTS
        :sync: base-26-plus

        .. code-block:: yaml
          :caption: rockcraft.yaml

          parts:
            go-framework.assets:
              stage:
                - app/migrate
                - app/migrate.sh
                - app/static
                - app/another_file_or_directory

The ``stage`` key supports glob patterns to define the list of files. See :ref:`filesets_explanation`
for the various ways you can specify files in your rock.

Adding the ``stage`` key to the project file overrides the default files to be included.
Files are excluded from the rock by defining ``stage`` and omitting the file to
be excluded.

.. _reference-go-framework-organize:

App binary
----------

If the main package is in the base directory and the Rockcraft ``name``
attribute is equal to the last element of the module path in ``go.mod``, the
extension finds the binary. For example, the module
``github.com/example/myapp`` requires the name ``myapp``. The same applies to a module ending in a version
suffix, such as ``github.com/example/myapp/v2``. Otherwise, packing
fails with a ``No such file or directory`` error, because the extension looks
for a binary named after the rock. Use the ``organize`` key as shown below.

The ``organize`` key specifies a different binary to be used as the
main application, without having to override the service command. For example,
if a Go application contains a ``main`` package in the directory
``cmd/anotherserver``, the following snippet will override the main application
to use the binary ``anotherserver``:

.. tab-set::

    .. tab-item:: Ubuntu 24.04 LTS
        :sync: base-24

        .. code-block:: yaml
          :caption: rockcraft.yaml

          parts:
            go-framework/install-app:
              organize:
                bin/anotherserver: usr/local/bin/<rockcraft project name>

    .. tab-item:: Ubuntu 26.04 LTS
        :sync: base-26-plus

        .. code-block:: yaml
          :caption: rockcraft.yaml

          parts:
            go-framework.install-app:
              organize:
                bin/anotherserver: usr/local/bin/<rockcraft project name>

Useful links
------------

:ref:`tutorial-build-a-rock-for-a-go-app`
