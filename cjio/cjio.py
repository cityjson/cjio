import copy
import glob
import json
import os.path
import sys
import warnings
from os import linesep
from pathlib import Path

import click

import cjio
from cjio import (
    cityjson,
    errors,
    utils,
    MODULE_TRIANGLE_AVAILABLE,
    MODULE_PYPROJ_AVAILABLE,
    MODULE_EARCUT_AVAILABLE,
    MODULE_CJVAL_AVAILABLE,
)
from cjio.floatEncoder import FloatEncoder

json.encoder.c_make_encoder = None
json.encoder.float = FloatEncoder


# -- https://stackoverflow.com/questions/47437472/in-python-click-how-do-i-see-help-for-subcommands-whose-parents-have-required
class PerCommandArgWantSubCmdHelp(click.Argument):
    def handle_parse_result(self, ctx, opts, args):
        # check to see if there is a --help on the command line
        if any(arg in ctx.help_option_names for arg in args):
            # if asking for help see if we are a subcommand name
            for arg in opts.values():
                if arg in ctx.command.commands:
                    # this matches a sub command name, and --help is
                    # present, let's assume the user wants help for the
                    # subcommand
                    args = [arg] + args
        return super(PerCommandArgWantSubCmdHelp, self).handle_parse_result(
            ctx, opts, args
        )


class MergeCommand(click.Command):
    """
    Command that stops parsing at the next command in the chain.

    On Windows, the console-script launcher expands wildcards before Python
    starts. This can pass several expanded file paths to ``merge`` instead of
    one pattern. Split the arguments at the next known subcommand so all of
    those paths are consumed as merge inputs.
    """

    def parse_args(self, ctx, args):
        command_names = set(ctx.parent.command.commands) if ctx.parent else set()
        split_index = len(args)
        for i, arg in enumerate(args):
            if arg in command_names:
                split_index = i
                break
        merge_args = args[:split_index]
        chained_args = args[split_index:]
        super().parse_args(ctx, merge_args)
        ctx.args = chained_args
        return chained_args


@click.group(chain=True)
@click.version_option(
    version=cjio.__version__,
    prog_name=cityjson.CITYJSON_VERSIONS_SUPPORTED[-1],
    message="cjio v%(version)s; supports CityJSON v%(prog)s",
)
@click.argument("input", cls=PerCommandArgWantSubCmdHelp)
@click.option(
    "--ignore_duplicate_keys",
    is_flag=True,
    help="Load a CityJSON file even if some City Objects have the same IDs (technically invalid file).",
)
@click.option("--suppress_msg", is_flag=True, help="Suppress all information/messages.")
@click.pass_context
def cli(context, input, ignore_duplicate_keys, suppress_msg):
    """Process and manipulate a CityJSON model, and allow
    different outputs. The different operators can be chained
    to perform several processing in one step, the CityJSON model
    goes through the different operators.

    Can read a file or from stdin (with a JSONL file as input).

    To get help on specific command, eg for 'validate':

    \b
        cjio validate --help

    Usage examples:

    \b
        cjio myfile.city.json info
        cjio myfile.city.json subset --id house12 save out.city.json
        cjio myfile.city.json crs_assign 7145 textures_remove export --format obj output.obj
        cat mystream.city.jsonl | cjio stdin info
    """
    context.ensure_object(dict)
    context.obj = {"argument": input, "suppress_msg": suppress_msg}


@cli.result_callback()
def process_pipeline(processors, input, ignore_duplicate_keys, suppress_msg):
    extensions = [".json", ".jsonl", ".off", ".poly"]  # -- input allowed
    try:
        if input == "stdin":
            cm = cityjson.read_stdin()
        else:
            f = click.open_file(input, mode="r", encoding="utf-8-sig")
            extension = os.path.splitext(input)[1].lower()
            if extension not in extensions:
                raise IOError(
                    "File type not supported (only .json, .jsonl, .off, and .poly)."
                )
            # -- OFF file
            if extension == ".off":
                print_cmd_status("Converting %s to CityJSON" % (input))
                cm = cityjson.off2cj(f)
            # -- POLY file
            elif extension == ".poly":
                print_cmd_status("Converting %s to CityJSON" % (input))
                cm = cityjson.poly2cj(f)
            # -- CityJSON file
            else:
                print_cmd_status("Parsing %s" % (input))
                cm = cityjson.reader(
                    file=f, ignore_duplicate_keys=ignore_duplicate_keys
                )
                try:
                    with warnings.catch_warnings(record=True) as w:
                        cm.check_version()
                        print_cmd_alert(w)
                except errors.CJInvalidVersion as e:
                    raise click.ClickException(e.msg)
    except ValueError as e:
        raise click.ClickException('%s: "%s".' % (e, input))
    except IOError as e:
        raise click.ClickException('Invalid file: "%s".\n%s' % (input, e))
    for processor in processors:
        cm = processor(cm)


@cli.command("print")
def print_cmd():
    """Print the (pretty formatted) JSON to the console."""

    def processor(cm):
        json_str = json.dumps(cm.j, indent="  ")
        print_cmd_info(json_str)
        return cm

    return processor


@cli.command("info")
@click.option("--long", is_flag=True, help="More details about the file.")
def info_cmd(long):
    """Output information about the dataset."""

    def processor(cm):
        print_cmd_status("=== Information ===")
        s = linesep.join(cm.get_info(long=long))
        print_cmd_info(s)
        print_cmd_status("=== Information ===")
        return cm

    return processor


@cli.command("export")
@click.argument(
    "format", type=click.Choice(["jsonl", "obj", "stl", "glb", "b3dm"]), required=True
)
@click.argument("filename")
@click.option(
    "--sloppy",
    is_flag=True,
    help="Use a more lenient triangulator (mapbox-earcut), which is also less robust.",
)
def export_cmd(filename, format, sloppy):
    """Export to another format.

    CityJSONSeq (JSONL/JSON Lines for streaming), OBJ, Binary glTF (glb), Batched 3DModel (b3dm), STL.
    The result can be stored either in a file, out piped to stdout (by choosing 'stdout' instead
    of a file).

    Currently, textures are only supported for CityJSONSeq and OBJ export.

    Usage examples:

    \b
        cjio myfile.city.json export obj myfile.obj
        cjio myfile.city.json export --sloppy obj myfile.obj
        cjio --suppress_msg myfile.city.json export jsonl stdout
    """

    def exporter(cm, sloppy):
        stdoutoutput = False
        if filename == "stdout":
            stdoutoutput = True
        else:
            output = utils.verify_filename(filename)
            if output["dir"]:
                os.makedirs(output["path"], exist_ok=True)
                input_filename = os.path.splitext(os.path.basename(cm.path))[0]
                output["path"] = os.path.join(
                    output["path"], "{f}.{ext}".format(f=input_filename, ext=format)
                )
            else:
                os.makedirs(os.path.dirname(output["path"]), exist_ok=True)
        # ---------- OBJ ----------
        if format.lower() == "obj":
            if stdoutoutput:
                buf = cm.export2obj(sloppy)
                buf.seek(0)
                for line in buf.readlines():
                    sys.stdout.write(line)
            else:
                print_cmd_status("Exporting CityJSON to OBJ (%s)" % (output["path"]))
                try:
                    mtl_path = Path(output["path"]).with_suffix(".mtl")
                    re = cm.export2obj(sloppy, mtl_path.name)
                    if isinstance(re, tuple):  # MTL file returned
                        obj, mtl = re[0], re[1]
                    else:
                        obj, mtl = re, None
                    # Write .obj
                    with click.open_file(output["path"], mode="w") as fo:
                        fo.write(obj.getvalue())
                    if mtl is not None:
                        # Write optional .mtl
                        with click.open_file(str(mtl_path), mode="w") as fmtl:
                            fmtl.write(mtl.getvalue())
                except IOError as e:
                    raise click.ClickException(
                        'Invalid output file: "%s".\n%s' % (output["path"], e)
                    )
        # ---------- STL ----------
        elif format.lower() == "stl":
            if stdoutoutput:
                buf = cm.export2stl(sloppy)
                buf.seek(0)
                for line in buf.readlines():
                    sys.stdout.write(line)
            else:
                print_cmd_status("Exporting CityJSON to STL (%s)" % (output["path"]))
                try:
                    with click.open_file(output["path"], mode="w") as fo:
                        re = cm.export2stl(sloppy)
                        fo.write(re.getvalue())
                except IOError as e:
                    raise click.ClickException(
                        'Invalid output file: "%s".\n%s' % (output["path"], e)
                    )
        # ---------- GLB ----------
        elif format.lower() == "glb":
            # -- TODO: glb stdout necessary?
            fname = os.path.splitext(os.path.basename(output["path"]))[0]
            bufferbin = "{}.glb".format(fname)
            binfile = os.path.join(os.path.dirname(output["path"]), bufferbin)
            print_cmd_status("Exporting CityJSON to glb %s" % binfile)
            glb = cm.export2glb()
            # TODO B: how many buffer can there be in the 'buffers'?
            try:
                glb.seek(0)
                with click.open_file(binfile, mode="wb") as bo:
                    bo.write(glb.getvalue())
            except IOError as e:
                raise click.ClickException(
                    'Invalid output file: "%s".\n%s' % (binfile, e)
                )
        # ---------- B3DM ----------
        elif format.lower() == "b3dm":
            # -- TODO: b3dm stdout necessary?
            fname = os.path.splitext(os.path.basename(output["path"]))[0]
            b3dmbin = "{}.b3dm".format(fname)
            binfile = os.path.join(os.path.dirname(output["path"]), b3dmbin)
            b3dm = cm.export2b3dm()
            print_cmd_status("Exporting CityJSON to b3dm %s" % binfile)
            print_cmd_warning(
                "Although the conversion works, the output is probably incorrect."
            )
            try:
                b3dm.seek(0)
                with click.open_file(binfile, mode="wb") as bo:
                    bo.write(b3dm.getvalue())
            except IOError as e:
                raise click.ClickException(
                    'Invalid output file: "%s".\n%s' % (binfile, e)
                )
        # ---------- JSONL ----------
        elif format.lower() == "jsonl":
            if stdoutoutput:
                with warnings.catch_warnings(record=True) as w:
                    buf = cm.export2jsonl()
                    print_cmd_warning(w)
                buf.seek(0)
                for line in buf.readlines():
                    sys.stdout.write(line)
            else:
                print_cmd_status(
                    "Exporting CityJSON to JSON Lines (%s)" % (output["path"])
                )
                try:
                    with click.open_file(output["path"], mode="w") as fo:
                        with warnings.catch_warnings(record=True) as w:
                            re = cm.export2jsonl()
                            print_cmd_warning(w)
                        fo.write(re.getvalue())
                except IOError as e:
                    raise click.ClickException(
                        'Invalid output file: "%s".\n%s' % (output["path"], e)
                    )

    def processor(cm):
        if (format != "jsonl") and (not MODULE_TRIANGLE_AVAILABLE):
            str = "OBJ|glTF|b3dm export skipped: Python module 'triangle' missing (to triangulate faces)"
            print_cmd_alert(str)
            str = "Install it: https://pypi.org/project/triangle/"
            print_cmd_warning(str)
            raise click.ClickException("Abort.")
        else:
            exporter(cm, sloppy)
        return cm

    return processor


@cli.command("save")
@click.argument("filename")
@click.option(
    "--indent",
    is_flag=True,
    help="Indent the file. Helpful when you want to examine the file in a text editor.",
)
@click.option(
    "--textures",
    default=None,
    type=str,
    help="Path to the new textures directory. This command copies the textures to a new location. Useful when creating an independent subset of a CityJSON file.",
)
def save_cmd(filename, indent, textures):
    """Save to a CityJSON file.

    Save to a file on disk, or 'stdout' pipes the file to the standart output.

    Usage examples:

    \b
        cjio myfile.city.json metadata_update save myfile.city.json
        cjio myfile.json upgrade save stdout
    """

    def saver(cm):
        stdoutoutput = False
        if filename == "stdout":
            stdoutoutput = True
        else:
            output = utils.verify_filename(filename)
            if output["dir"]:
                os.makedirs(output["path"], exist_ok=True)
                input_filename = os.path.splitext(os.path.basename(cm.path))[0]
                output["path"] = os.path.join(
                    output["path"], "{f}.{ext}".format(f=input_filename, ext="json")
                )
            else:
                os.makedirs(os.path.dirname(output["path"]), exist_ok=True)
        if stdoutoutput:
            if indent:
                json_str = json.dumps(cm.j, indent="\t")
                sys.stdout.write(json_str)
            else:
                json_str = json.dumps(cm.j, separators=(",", ":"))
                sys.stdout.write(json_str)
        else:
            print_cmd_status("Saving CityJSON to a file %s" % output["path"])
            try:
                fo = click.open_file(output["path"], mode="w")
                if textures:
                    cm.copy_textures(textures)
                if indent:
                    json_str = json.dumps(cm.j, indent="\t")
                else:
                    json_str = json.dumps(cm.j, separators=(",", ":"))
                fo.write(json_str)
            except IOError as e:
                raise click.ClickException(
                    "Invalid output file: %s \n%s" % (output["path"], e)
                )

    def processor(cm):
        saver(cm)
        return cm

    return processor


@cli.command("validate")
def validate_cmd():
    """
    Validate the CityJSON:
    (1) against its schemas
    (2) against the (potential) Extensions schemas
    (3) extra validations

    (see https://github.com/cityjson/cjval#what-is-validated-exactly for details)

    The Extensions in the files are fetched automatically.

    \b
        $ cjio myfile.city.json validate
    """

    def processor(cm):
        if not MODULE_CJVAL_AVAILABLE:
            str = "Validation skipped: Python module 'cjvalpy' not installed"
            print_cmd_alert(str)
            str = "To install it: https://www.github.com/cityjson/cjvalpy"
            print_cmd_warning(str)
            str = "Alternatively use the web-app: https://validator.cityjson.org"
            print_cmd_warning(str)
            raise click.ClickException("Abort.")
        print_cmd_status("Validation (with official CityJSON schemas)")
        try:
            re = cm.validate()
            print_cmd_info(re)
        except Exception as e:
            print_cmd_alert("Error: {}".format(e))
        return cm

    return processor


@cli.command("merge", cls=MergeCommand)
@click.argument("filepattern", nargs=-1)
def merge_cmd(filepattern):
    """
    Merge the current CityJSON with other ones.
    All City Objects with their textures/materials/templates are handled.

    Possible to give a wildcard but put it between quotes:

        $ cjio myfile.city.json merge '/home/elvis/temp/*.json' save merged.city.json

    Multiple files or patterns can also be given:

        $ cjio myfile.city.json merge one.city.json two.city.json save merged.city.json
    """

    def processor(cm):
        print_cmd_status("Merging files")
        lsCMs = []
        for pattern in filepattern:
            for i in glob.glob(pattern):
                try:
                    f = click.open_file(i, mode="r", encoding="utf-8-sig")
                    lsCMs.append(cityjson.reader(f))
                except IOError as err:
                    raise click.ClickException('%s: "%s".' % (err, input))
        if len(lsCMs) == 0:
            print_cmd_info("WARNING: No files to merge.")
        else:
            cm.merge(lsCMs)
        return cm

    return processor


@cli.command("subset")
@click.option(
    "--id",
    multiple=True,
    help="The ID of the City Objects; can be used multiple times.",
)
@click.option("--bbox", nargs=4, type=float, help="2D bbox: minx miny maxx maxy.")
@click.option("--radius", nargs=3, type=float, help="x y radius")
@click.option("--random", type=int, help="Number of random City Objects to select.")
@click.option(
    "--cotype", multiple=True, help="The City Object types; can be used multiple times."
)
@click.option(
    "--exclude",
    is_flag=True,
    help="Excludes the selection, thus delete the selected object(s).",
)
def subset_cmd(id, bbox, random, cotype, radius, exclude):
    """
    Create a subset, City Objects can be selected by:
    (1) IDs of City Objects;
    (2) bbox;
    (3) City Object type(s);
    (4) randomly.

    These can be combined, except random which overwrites others.

    Option '--exclude' excludes the selected objects, or "reverse" the selection.

    Usage examples:

    \b
        cjio myfile.city.json subset --bbox 104607 490148 104703 490257 save out.city.json
        cjio myfile.city.json subset --radius 500.0 610.0 50.0 --exclude save out.city.json
        cjio myfile.city.json subset --id house12 save out.city.json
        cjio myfile.city.json subset --random 5 save out.city.json
        cjio myfile.city.json subset --cotype LandUse --cotype Building save out.city.json
    """

    def processor(cm):
        print_cmd_status("Subset of CityJSON")
        s = copy.deepcopy(cm)
        if random is not None:
            s = s.get_subset_random(random, exclude=exclude)
            return s
        elif radius is not None and len(radius) > 0:
            s = s.get_subset_radius(radius[0], radius[1], radius[2], exclude=exclude)
        elif id is not None and len(id) > 0:
            s = s.get_subset_ids(id, exclude=exclude)
        elif bbox is not None and len(bbox) > 0:
            s = s.get_subset_bbox(bbox, exclude=exclude)
        elif cotype is not None:
            s = s.get_subset_cotype(cotype, exclude=exclude)
        else:
            click.BadArgumentUsage(
                "You must provide one of the options for subset; --id, --bbox, --random, --cotype"
            )
        return s

    return processor


@cli.command("vertices_clean")
def vertices_clean_cmd():
    """
    Remove duplicate vertices + orphan vertices
    """

    def processor(cm):
        print_cmd_status("Clean the file")
        cm.remove_duplicate_vertices()
        cm.remove_orphan_vertices()
        return cm

    return processor


@cli.command("materials_remove")
def materials_remove_cmd():
    """
    Remove all materials.
    """

    def processor(cm):
        print_cmd_status("Remove all material")
        cm.remove_materials()
        return cm

    return processor


@cli.command("textures_remove")
def textures_remove_cmd():
    """
    Remove all textures.
    """

    def processor(cm):
        print_cmd_status("Remove all textures")
        cm.remove_textures()
        return cm

    return processor


@cli.command("crs_assign")
@click.argument("newepsg", type=int)
def crs_assign_cmd(newepsg):
    """
    Assign a (new) CRS (an EPSG).
    Can be used to assign one to a file that doesn't have any, or update one.

    To reproject (and thus modify all the values of the coordinates) use reproject().
    """

    def processor(cm):
        print_cmd_status("Assign EPSG:%d" % newepsg)
        cm.set_epsg(newepsg)
        return cm

    return processor


@cli.command("crs_reproject")
@click.argument("epsg", type=int)
@click.option("--digit", type=click.IntRange(1, 12), help="Number of digits to keep.")
def crs_reproject_cmd(epsg, digit):
    """
    Reproject to a new EPSG.
    The current CityJSON must have an EPSG defined
    (which can be done with function epsg_assign).
    It is possible to define the number of digits that will be kept for the result with --digit.

        $ cjio myfile.city.json crs_reproject --digit 7 4979 save newfile.city.json
    """

    def processor(cm):
        if not MODULE_PYPROJ_AVAILABLE:
            str = "Reprojection skipped: Python module 'pyproj' missing (to reproject coordinates)"
            print_cmd_alert(str)
            str = "Install it: https://pypi.org/project/pyproj/"
            print_cmd_warning(str)
            raise click.ClickException("Abort.")
        print_cmd_status("Reproject to EPSG:%d" % epsg)
        if cm.get_epsg() is None:
            print_cmd_warning(
                "WARNING: CityJSON has no EPSG defined, can't be reprojected."
            )
        else:
            with warnings.catch_warnings(record=True) as w:
                cm.reproject(epsg, digit)
                print_cmd_warning(w)
        return cm

    return processor


@cli.command("upgrade")
@click.option(
    "--digit",
    default=3,
    type=click.IntRange(1, 12),
    help="Number of digits to keep to compress.",
)
def upgrade_cmd(digit):
    """
    Upgrade the CityJSON to the latest version.
    It takes care of *everything* (touch wood).

        $ cjio myfile.city.json upgrade save upgraded.city.json

    For v1.1+, the file needs to be compressed, and you can
    speficy the number of digits to keep (default=3)

        $ cjio myfile.city.json upgrade --digit 2 save upgraded.city.json
    """

    def processor(cm):
        vlatest = cityjson.CITYJSON_VERSIONS_SUPPORTED[-1]
        print_cmd_status("Upgrade CityJSON file to v%s" % vlatest)
        re, reasons = cm.upgrade_version(vlatest, digit)
        if not re:
            print_cmd_warning("WARNING: %s" % (reasons))
        return cm

    return processor


@cli.command("textures_locate")
def textures_locate_cmd():
    """
    Print the location of the texture files.

        $ cjio input.city.json textures_locate
    """

    def processor(cm):
        print_cmd_status("Locating the textures")
        try:
            loc = cm.get_textures_location()
            if loc is None:
                print_cmd_info("This file does not have textures")
            else:
                print_cmd_info("Textures location: %s" % loc)
        except Exception as e:
            print_cmd_warning(str(e))
        return cm

    return processor


@cli.command("textures_update")
@click.argument("newlocation", type=str)
@click.option(
    "--relative", is_flag=True, help="Convert texture file paths to relative paths."
)
def textures_update_cmd(newlocation, relative):
    """
    Update the location of the texture files.
    Can be used if the texture files were moved to new directory.

      $ cjio input.city.json textures_update /new/textures/location save out.city.json
      $ cjio input.city.json textures_update /new/textures/relative/location --relative save out.city.json
    """

    def processor(cm):
        print_cmd_status("Updating location of textures")
        cm.update_textures_location(newlocation, relative=relative)
        return cm

    return processor


@cli.command("lod_filter")
@click.argument("lod", type=str)
def lod_filter_cmd(lod):
    """
    Filter only one LoD for a dataset.
    To use on datasets having more than one LoD for the city objects.
    For each city object, it keeps only the geometries having the LoD
    passed as parameter; if a city object doesn't have this LoD then
    it ends up with an empty geometry.

        $ cjio myfile.city.json lod_filter 2.2 save myfile_lod2.city.json

    """

    def processor(cm):
        print_cmd_status('Filter LoD: "%s"' % lod)
        cm.filter_lod(lod)
        return cm

    return processor


@cli.command("attribute_remove")
@click.argument("attr", type=str, nargs=1)
def attribute_remove_cmd(attr):
    """
    Remove an attribute.
    If it's not present nothing is done.
    That's it.

        $ cjio myfile.city.json attribute_remove roofType info
    """

    def processor(cm):
        print_cmd_status('Remove attribute: "%s"' % attr)
        cm.remove_attribute(attr)
        return cm

    return processor


@cli.command("attribute_rename")
@click.argument("oldattr", type=str, nargs=1)
@click.argument("newattr", type=str, nargs=1)
def attribute_rename_cmd(oldattr, newattr):
    """
    Rename an attribute.
    If it's not present nothing is done, and its value is kept.
    That's it.

        $ cjio myfile.city.json attribute_rename oldAttr newAttr info
    """

    def processor(cm):
        print_cmd_status('Rename attribute: "%s" => "%s"' % (oldattr, newattr))
        cm.rename_attribute(oldattr, newattr)
        return cm

    return processor


@cli.command("crs_translate")
@click.option("--minxyz", nargs=3, type=float, help="(x, y, z)")
def crs_translate_cmd(minxyz):
    """
    Translate the coordinates.
    By default, they are all moved by (-minx, -miny, -minz),
    so the values are smaller (often useful for further processing data).
    The CRS/EPSG is updated to 'None'.
    Three specific values for the translation can also be given with --minxyz.

        $ cjio myfile.city.json crs_translate save out.city.json
        $ cjio myfile.city.json crs_translate --minxyz -100 -25 -1 save out.city.json
    """

    def processor(cm):
        print(minxyz)
        if minxyz is None:
            bbox = cm.translate(None)
        else:
            bbox = cm.translate(minxyz)
        print_cmd_status(
            "Translating the file by: (%f, %f, %f)" % (bbox[0], bbox[1], bbox[2])
        )
        return cm

    return processor


@cli.command("metadata_get")
def metadata_get_cmd():
    """
    Show the metadata of this dataset.

    The difference between 'info' and this command is that this
    command lists the "pure" metadata as stored in the file.
    The 'info' command should be used when an overview of the
    file is needed.
    """

    def processor(cm):
        j = {}
        if cm.has_metadata():
            j.update(cm.get_metadata())
        print_cmd_info(json.dumps(j, indent=2))
        return cm

    return processor


@cli.command("metadata_extended_remove")
def metadata_remove_cmd():
    """
    Remove the deprecated +metadata-extended properties.
    Modify/update the dataset.
    """

    def processor(cm):
        print_cmd_status("Remove the +metadata-extended property")
        cm.metadata_extended_remove()
        return cm

    return processor


@cli.command("triangulate")
@click.option(
    "--sloppy",
    is_flag=True,
    help="Use a more lenient triangulator (mapbox-earcut), which is also less robust.",
)
def triangulate_cmd(sloppy):
    """
    Triangulate every surface.

    If the robust method fails (crash) then it is caused by invalid input.
    You can use the option '--sloppy' which uses a more lenient library (mapbox-earcut),
    but watch out it is less robust (collapsed triangles could be created!).

    Takes care of updating: (1) semantics; (2) textures; (3) material.

    sage examples:

    \b
        cjio myfile.city.json triangulate save mytriangles.city.json
        cjio myfile.city.json triangulate --sloppy save mytriangles.city.json
    """

    # -- mapbox_earcut available?
    def processor(cm):
        print_cmd_status("Triangulate the CityJSON file")
        if not MODULE_TRIANGLE_AVAILABLE:
            str = "Cannot triangulate: Python module 'triangle' missing. Stopping here."
            print_cmd_alert(str)
            str = "Install it: https://pypi.org/project/triangle/"
            print_cmd_warning(str)
            raise click.ClickException("Abort.")
            return cm
        if not (cm.is_triangulated()):
            if sloppy and not MODULE_EARCUT_AVAILABLE:
                str = "Cannot triangulate: Python module 'mapbox_earcut' missing. Stopping here."
                print_cmd_alert(str)
                str = "Install it: https://pypi.org/project/mapbox-earcut/"
                print_cmd_warning(str)
                raise click.ClickException("Abort.")
            else:
                cm.triangulate(sloppy)
        else:
            print_cmd_status("This file is already triangulated!")
        return cm

    return processor


def _print_cmd(s, **styles):
    if isinstance(s, str):
        click.secho(s, **styles)
    elif isinstance(s, list):
        for w in s:
            if isinstance(w, warnings.WarningMessage):
                click.secho(w.message, **styles)
            else:
                raise TypeError(
                    "Can only print CLI warning from a string or a list of warning.WarningMessage"
                )
    else:
        raise TypeError(
            "Can only print CLI warning from a string or a list of warning.WarningMessage"
        )


@click.pass_context
def print_cmd_info(ctx, s):
    if not ctx.obj["suppress_msg"]:
        _print_cmd(s)


@click.pass_context
def print_cmd_status(ctx, s):
    if not ctx.obj["suppress_msg"]:
        _print_cmd(s, bg="cyan", fg="black")


@click.pass_context
def print_cmd_substatus(ctx, s):
    if not ctx.obj["suppress_msg"]:
        _print_cmd(s, fg="cyan")


@click.pass_context
def print_cmd_warning(ctx, s):
    if not ctx.obj["suppress_msg"]:
        _print_cmd(s, reverse=True, fg="yellow")


@click.pass_context
def print_cmd_alert(ctx, s):
    if not ctx.obj["suppress_msg"]:
        _print_cmd(s, reverse=True, fg="red")


# Needed for the executable created by PyInstaller
if getattr(sys, "frozen", False):
    cli(sys.argv[1:])
