from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin


from references import DEFAULT, REFERENCES


# What guarantees the expected result of a shared case:
# - language_spec: the Python language reference.
# - stdlib_spec: the standard library documentation for the reference version.
# - cpython_behavior: observed CPython behavior that the documentation does not promise.
# - optional_capability: an optional module, build feature or platform capability.
# - unclassified: nobody has checked the documentation yet.
CONTRACT_KINDS = ("language_spec", "stdlib_spec", "cpython_behavior", "optional_capability", "unclassified")


@dataclass(frozen=True)
class Probe:
    id: str
    api: str
    title: str
    expression: str
    expected: str
    # An upstream CPython test that checks the same behavior. Every case is
    # written for this dashboard; None means no upstream test checks it.
    upstream: str | None
    setup: str = ""

    @property
    def module(self):
        return self.api.split(".")[0]

    @property
    def contract(self):
        return CONTRACTS.get(self.id, ("unclassified", None))[0]

    def contract_source(self, reference=REFERENCES[DEFAULT]):
        """The paragraph of the reference version's documentation that states the expected result.
        The language reference sits next to the library documentation, at ../reference/."""
        anchor = CONTRACTS.get(self.id, ("unclassified", None))[1]
        return urljoin(reference.docs_root, anchor) if anchor else None


PROBES = (
    Probe("json-empty", "json.loads", "Decode an empty object", "api('{}')",
          "dict: {}", "test.test_json.test_decode.TestPyDecode.test_empty_objects"),
    Probe("json-whitespace", "json.loads", "Allow whitespace around separators", "api('{  \"reponse\"  :  42  }')", "dict: {'reponse': 42}",
          "test.test_json.test_decode.TestPyDecode.test_decoder_optimizations"),
    Probe("json-extra-data", "json.loads", "Reject extra data after a value", "api('[1, 2]3')", "exception: json.JSONDecodeError",
          "test.test_json.test_decode.TestPyDecode.test_extra_data"),
    Probe("json-unicode", "json.loads", "Decode a character outside the Basic Multilingual Plane",
          r"ord(api('\"\\ud83d\\ude80\"'))", "int: 128640",
          "test.test_json.test_unicode.TestPyUnicode.test_big_unicode_decode"),
    Probe("json-parse-int", "json.loads", "Convert integers with parse_int", "api('7', parse_int=float)", "float: 7.0",
          "test.test_json.test_decode.TestPyDecode.test_float"),
    Probe("json-separators", "json.dumps", "Customize output separators", "api({'a': [1, 2]}, separators=(',', ':'))", "str: '{\"a\":[1,2]}'",
          "test.test_json.test_separators.TestPySeparators.test_separators"),
    Probe("struct-pack", "struct.pack", "Pack a big-endian integer", "api('>H', 0x1234)", "bytes: b'\\x124'", None),
    Probe("struct-unpack", "struct.unpack", "Unpack a signed little-endian integer",
          r"api('<h', b'\xfe\xff')", "tuple: (-2,)", None),
    Probe("struct-calcsize", "struct.calcsize", "Count padding bytes", "api('>B3xH')", "int: 6", None),
    Probe("struct-unpack-from", "struct.unpack_from", "Read from an offset", r"api('>H', b'x\x01\x02', 1)", "tuple: (258,)", "test.test_struct.StructTest.test_unpack_from"),
    Probe("struct-invalid-format", "struct.calcsize", "Reject an unknown format", "api('Z')", "exception: struct.error", "test.test_struct.StructTest.test_consistence"),
    Probe("struct-iter", "struct.iter_unpack", "Unpack multiple records", r"list(api('>H', b'\x00\x01\x00\x02'))", "list: [(1,), (2,)]",
          "test.test_struct.UnpackIteratorTest.test_module_func"),
    Probe("binascii-hex", "binascii.hexlify", "Encode bytes as hexadecimal", r"api(b'\x00\xff')", "bytes: b'00ff'", "test.test_binascii.BinASCIITest.test_hex"),
    Probe("binascii-unhex", "binascii.unhexlify", "Decode mixed-case hexadecimal", "api('00Ff')", "bytes: b'\\x00\\xff'", None),
    Probe("binascii-odd-hex", "binascii.unhexlify", "Reject a single hex digit", "api('a')", "exception: binascii.Error", "test.test_binascii.BinASCIITest.test_hex"),
    Probe("binascii-base64-decode", "binascii.a2b_base64", "Decode padded Base64", "api(b'YWI=')", "bytes: b'ab'", "test.test_binascii.BinASCIITest.test_base64valid"),
    Probe("binascii-base64-newline", "binascii.b2a_base64", "Omit the Base64 trailing newline",
          "api(b'ab', newline=False)", "bytes: b'YWI='", "test.test_binascii.BinASCIITest.test_b2a_base64_newline"),
    Probe("binascii-crc32", "binascii.crc32", "Compute an unsigned CRC-32", "api(b'123456789')", "int: 3421780262", "test.test_binascii.BinASCIITest.test_crc32"),
    Probe("binascii-crc-hqx", "binascii.crc_hqx", "Compute CRC-16 with an initial value",
          "api(b'123456789', 0xffff)", "int: 10673", "test.test_binascii.BinASCIITest.test_crc_hqx"),
    Probe("math-sqrt", "math.sqrt", "Compute an exact square root", "api(81)", "float: 9.0", "test.test_math.MathTests.testSqrt"),
    Probe("math-sqrt-negative", "math.sqrt", "Reject a negative argument to square root",
          "api(-1)", "exception: ValueError", "test.test_math.MathTests.testSqrt"),
    Probe("math-floor", "math.floor", "Round a negative number down", "api(-1.25)", "int: -2", "test.test_math.MathTests.testFloor"),
    Probe("math-nan", "math.isnan", "Identify a NaN", "api(float('nan'))", "bool: True", "test.test_math.MathTests.testIsnan"),
    Probe("math-isclose", "math.isclose", "Use absolute tolerance near zero", "api(0.0, 1e-10, abs_tol=1e-9)", "bool: True", "test.test_math.IsCloseTests.test_near_zero"),
    Probe("math-gcd", "math.gcd", "Compute the GCD with a negative argument", "api(-18, 24)", "int: 6", "test.test_math.MathTests.testGcd"),

    # Regular expressions cover Unicode, capture semantics and control of backtracking.
    Probe("re-atomic", "re.fullmatch", "Do not backtrack into an atomic group",
          "api('(?>ab|a)b', 'ab') is None", "bool: True", "test.test_re.ReTests.test_fullmatch_atomic_grouping"),
    Probe("re-possessive", "re.fullmatch", "Do not give characters back after a possessive quantifier",
          "api('a*+a', 'aaa') is None", "bool: True", "test.test_re.ReTests.test_fullmatch_possessive_quantifiers"),
    Probe("re-unicode-fold", "re.fullmatch", "Apply Unicode case folding to character ranges",
          "api('[A-Z]', 'K', module.IGNORECASE) is not None", "bool: True", "test.test_re.ReTests.test_ignore_case_range"),
    Probe("re-ascii-fold", "re.fullmatch", "Restrict case folding with the ASCII flag",
          "api('[A-Z]', 'K', module.IGNORECASE | module.ASCII) is None", "bool: True", "test.test_re.ReTests.test_ignore_case_range"),
    Probe("re-conditional", "re.fullmatch", "Use a named group in a conditional branch",
          "api('(?P<quote><)?x(?(quote)>|!)', '<x>').groupdict()", "dict: {'quote': '<'}",
          "test.test_re.ReTests.test_re_groupref_exists"),
    Probe("re-lookbehind", "re.compile", "Reject a variable-width lookbehind",
          "api('(?<=a+)b')", "exception: re.error", None),

    # Decimal equality alone would miss changes in exponent, flags and context.
    Probe("decimal-half-even", "decimal.Decimal.quantize", "Round ties to even digits",
          "(str(api(module.Decimal('2.5'), module.Decimal('1'), rounding=module.ROUND_HALF_EVEN)), "
          "str(api(module.Decimal('3.5'), module.Decimal('1'), rounding=module.ROUND_HALF_EVEN)))",
          "tuple: ('2', '4')", None),
    Probe("decimal-context", "decimal.localcontext", "Restore precision after leaving a local context",
          "(inside, module.getcontext().prec == original)", "tuple: ('0.333', True)",
          "test.test_decimal.PyContextWithStatement.test_local_context_kwargs_does_not_overwrite_existing_argument",
          setup="""
              original = module.getcontext().prec
              with api(prec=3):
                  inside = str(module.Decimal(1) / module.Decimal(3))
          """),
    Probe("decimal-trap", "decimal.Context.divide", "Raise an exception for a trapped inexact result",
          "api(context, module.Decimal(1), module.Decimal(3))", "exception: decimal.Inexact",
          None,
          setup="""
              context = module.Context(prec=3)
              context.traps[module.Inexact] = True
          """),
    Probe("decimal-flags", "decimal.Context.divide", "Set flags when division rounds the result",
          "(str(quotient), bool(context.flags[module.Inexact]), bool(context.flags[module.Rounded]))",
          "tuple: ('0.333', True, True)", None,
          setup="""
              context = module.Context(prec=3)
              quotient = api(context, module.Decimal(1), module.Decimal(3))
          """),

    # Validate decoded bytes and stream state, never the compressor's representation.
    Probe("zlib-eof", "zlib.decompressobj", "Detect an incomplete stream until the trailer arrives",
          "(before, decoder.eof, decoded == original)", "tuple: (False, True, True)",
          "test.test_zlib.CompressObjectTestCase.test_decompress_eof_incomplete_stream",
          setup="""
              original = b'python' * 16
              encoded = module.compress(original)
              decoder = api()
              decoded = decoder.decompress(encoded[:-2])
              before = decoder.eof
              decoded += decoder.decompress(encoded[-2:])
          """),
    Probe("zlib-unused", "zlib.decompressobj", "Preserve bytes after a compressed stream",
          "(decoder.decompress(module.compress(b'payload') + b'next'), decoder.unused_data)",
          "tuple: (b'payload', b'next')", "test.test_zlib.CompressObjectTestCase.test_decompress_unused_data",
          setup="decoder = api()"),
    Probe("zlib-max-length", "zlib.decompressobj", "Resume decoding after an output limit",
          "(first, had_tail, len(rest), decoder.eof)", "tuple: (b'ababa', True, 195, True)",
          "test.test_zlib.CompressObjectTestCase.test_decompressmaxlen",
          setup="""
              decoder = api()
              first = decoder.decompress(module.compress(b'ab' * 100), max_length=5)
              tail = decoder.unconsumed_tail
              had_tail = bool(tail)
              rest = decoder.decompress(tail)
          """),
    Probe("zlib-dictionary", "zlib.compressobj", "Decode a stream made with a preset dictionary",
          "(decoder.decompress(encoded), decoder.eof)", "tuple: (b'common prefix: blue', True)",
          "test.test_zlib.CompressObjectTestCase.test_dictionary",
          setup="""
              dictionary = b'common prefix: red and blue and green'
              encoder = api(zdict=dictionary)
              encoded = encoder.compress(b'common prefix: blue') + encoder.flush()
              decoder = module.decompressobj(zdict=dictionary)
          """),
    Probe("zlib-window", "zlib.compress", "Select a gzip wrapper using the window parameter",
          "(encoded[:2], module.decompress(encoded, wbits=31))", "tuple: (b'\\x1f\\x8b', b'output')",
          "test.test_zlib.CompressObjectTestCase.test_wbits",
          setup="encoded = api(b'output', wbits=31)"),

    # SQLite examples use local, in-memory databases.
    Probe("sqlite-rollback", "sqlite3.connect", "Roll back an insert after a commit",
          "(inside, connection.in_transaction, rows)", "tuple: (True, False, [(1,)])",
          "test.test_sqlite3.test_dbapi.ConnectionTests.test_in_transaction",
          setup="""
              connection = api(':memory:')
              connection.execute('create table example (value integer)')
              connection.execute('insert into example values (?)', (1,))
              connection.commit()
              connection.execute('insert into example values (?)', (2,))
              inside = connection.in_transaction
              connection.rollback()
              rows = connection.execute('select value from example').fetchall()
          """),
    Probe("sqlite-binding", "sqlite3.Connection.execute", "Bind named parameters with SQL punctuation in the value",
          "api(connection, 'select :item, :count', {'item': \"it's here\", 'count': 7}).fetchone()",
          "tuple: (\"it's here\", 7)", "test.test_sqlite3.test_dbapi.CursorTests.test_execute_dict_mapping",
          setup="connection = module.connect(':memory:')"),
    Probe("sqlite-row", "sqlite3.Row", "Look up result column names without matching case",
          "(row['label'], row['LABEL'], row[-1], row.keys())", "tuple: ('value', 'value', 4, ['Label', 'count'])",
          "test.test_sqlite3.test_factory.RowFactoryTests.test_sqlite_row_index",
          setup="""
              connection = module.connect(':memory:')
              connection.row_factory = module.Row
              row = connection.execute("select 'value' as Label, 4 as count").fetchone()
          """),
    Probe("sqlite-unique", "sqlite3.Connection.execute", "Raise IntegrityError on a duplicate key",
          "api(connection, 'insert into example values (1)')", "exception: sqlite3.IntegrityError",
          None,
          setup="""
              connection = module.connect(':memory:')
              connection.execute('create table example (value integer unique)')
              connection.execute('insert into example values (1)')
          """),
    Probe("sqlite-blob", "sqlite3.Connection.blobopen", "Write and read bytes at an offset in a blob",
          "raw", "bytes: b'\\x00xy\\x00'", "test.test_sqlite3.test_dbapi.BlobTests.test_blob_write_at_offset",
          setup="""
              connection = module.connect(':memory:')
              connection.execute('create table example (data blob)')
              connection.execute('insert into example values (zeroblob(4))')
              with api(connection, 'example', 'data', 1) as blob:
                  blob.seek(1)
                  blob.write(b'xy')
                  blob.seek(0)
                  raw = blob.read()
          """),
    Probe("sqlite-function", "sqlite3.Connection.create_function", "Register a deterministic SQL function",
          "connection.execute('select triple(4)').fetchone()", "tuple: (12,)",
          "test.test_sqlite3.test_userfunctions.FunctionTests.test_func_deterministic",
          setup="""
              connection = module.connect(':memory:')
              api(connection, 'triple', 1, lambda n: n * 3, deterministic=True)
          """),

    # SSL probes use buffers only and make no network connections.
    Probe("ssl-bio-pending", "ssl.MemoryBIO", "Track pending bytes after a partial read",
          "(bio.pending, bio.read(2), bio.pending, bio.read())", "tuple: (4, b'ab', 2, b'cd')",
          "test.test_ssl.MemoryBIOTests.test_pending", setup="bio = api()\nbio.write(b'abcd')"),
    Probe("ssl-bio-eof", "ssl.MemoryBIO", "Report EOF once read buffers are empty",
          "(bio.eof, bio.read(), bio.eof)", "tuple: (False, b'ab', True)",
          "test.test_ssl.MemoryBIOTests.test_eof",
          setup="bio = api()\nbio.write(b'ab')\nbio.write_eof()"),
    Probe("ssl-client-policy", "ssl.SSLContext", "Enable peer verification and hostname checks for TLS clients",
          "(context.verify_mode == module.CERT_REQUIRED, context.check_hostname)", "tuple: (True, True)",
          "test.test_ssl.ContextTests.test_context_client_server", setup="context = api(module.PROTOCOL_TLS_CLIENT)"),
    Probe("ssl-client-hostname", "ssl.SSLContext.wrap_bio", "Expose the configured hostname on an SSL object",
          "api(context, module.MemoryBIO(), module.MemoryBIO(), server_hostname='example.test').server_hostname",
          "str: 'example.test'", None,
          setup="context = module.SSLContext(module.PROTOCOL_TLS_CLIENT)"),

    Probe("mmap-overlap", "mmap.mmap", "Move overlapping ranges within a memory map",
          "region[:6]", "bytes: b'aabcdf'", "test.test_mmap.MmapTests.test_move",
          setup="region = api(-1, 6)\nregion[:] = b'abcdef'\nregion.move(1, 0, 4)"),
    Probe("mmap-memoryview", "mmap.mmap", "Reject closing a map with an active memory view",
          "region.close()", "exception: BufferError", None,
          setup="region = api(-1, 4)\nview = memoryview(region)"),
    Probe("mmap-slice", "mmap.mmap", "Assign to a strided memory map slice",
          "region[:]", "bytes: b'xbydzf'", "test.test_mmap.MmapTests.test_extended_set_del_slice",
          setup="region = api(-1, 6)\nregion[:] = b'abcdef'\nregion[::2] = b'xyz'"),
    Probe("mmap-seek", "mmap.mmap", "Seek backwards from the end before reading",
          "(region.tell(), region.read(2))", "tuple: (4, b'ef')", "test.test_mmap.MmapTests.test_basic",
          setup="region = api(-1, 6)\nregion[:] = b'abcdef'\nregion.seek(-2, 2)"),

    Probe("codecs-split-utf8", "codecs.getincrementaldecoder", "Decode a Unicode character split across chunks",
          r"(decoder.decode(b'\xe2\x82'), decoder.decode(b'\xac', final=True))", "tuple: ('', '€')",
          "test.test_codecs.UTF8Test.test_partial", setup="decoder = api('utf-8')()"),
    Probe("codecs-truncated-utf8", "codecs.getincrementaldecoder", "Reject a truncated UTF-8 sequence at EOF",
          "decoder.decode(b'', final=True)", "exception: UnicodeDecodeError", None,
          setup=r"""
              decoder = api('utf-8')()
              decoder.decode(b'\xe2\x82')
          """),
    Probe("codecs-surrogateescape", "codecs.decode", "Preserve invalid UTF-8 bytes with surrogateescape",
          r"ord(api(b'\xff', 'utf-8', 'surrogateescape'))", "int: 56575", "test.test_codecs.SurrogateEscapeTest.test_utf8"),
    Probe("codecs-bom", "codecs.getincrementaldecoder", "Consume a UTF-8 BOM split across chunks",
          r"(decoder.decode(b'\xef'), decoder.decode(b'\xbb\xbfA', final=True))", "tuple: ('', 'A')",
          "test.test_codecs.UTF8SigTest.test_partial", setup="decoder = api('utf-8-sig')()"),

    Probe("datetime-offset", "datetime.datetime.fromisoformat", "Preserve a non-hour UTC offset",
          "api('2024-02-29T12:30:15+05:45').isoformat()", "str: '2024-02-29T12:30:15+05:45'",
          "test.datetimetester.TestDateTime.test_fromisoformat_timezone"),
    Probe("datetime-utc", "datetime.datetime.fromisoformat", "Parse the ISO 8601 UTC suffix",
          "api('2024-02-29T12:30:15Z').isoformat()", "str: '2024-02-29T12:30:15+00:00'",
          "test.datetimetester.TestDateTime.test_fromisoformat_datetime_examples"),
    Probe("datetime-invalid-date", "datetime.date.fromisoformat", "Reject an impossible leap-day date",
          "api('2023-02-29')", "exception: ValueError", "test.datetimetester.TestDate.test_fromisoformat_fails"),
    Probe("zoneinfo-fold", "zoneinfo.ZoneInfo.from_file", "Disambiguate the repeated hour at a DST transition",
          "(earlier.isoformat(), later.isoformat(), int(later.timestamp() - earlier.timestamp()))",
          "tuple: ('2021-11-07T01:30:00-04:00', '2021-11-07T01:30:00-05:00', 3600)",
          "test.test_zoneinfo.test_zoneinfo.ZoneInfoTest.test_folds_and_gaps",
          setup=r"""
              from datetime import datetime
              from io import BytesIO
              from struct import pack

              header = b'TZif' + bytes(16) + pack('>6I', 0, 0, 0, 2, 2, 8)
              transitions = pack('>2i2B', 1615705200, 1636264800, 0, 1)
              offsets = pack('>iBBiBB', -14400, 1, 0, -18000, 0, 4)
              zone = api(BytesIO(header + transitions + offsets + b'EDT\0EST\0'), key='Example/Fold')
              earlier = datetime(2021, 11, 7, 1, 30, tzinfo=zone, fold=0)
              later = earlier.replace(fold=1)
          """),

    Probe("csv-multiline", "csv.reader", "Read a quoted field across physical lines",
          "list(api(['\"a\\n', 'b\",c\\n']))", "list: [['a\\nb', 'c']]",
          "test.test_csv.Test_Csv.test_roundtrip_quoteed_newlines"),
    Probe("csv-nul", "csv.reader", "Preserve an embedded null in a CSV field",
          r"list(api(['data\0field,2']))", "list: [['data\\x00field', '2']]", "test.test_csv.Test_Csv.test_read_nul"),
    Probe("csv-strict", "csv.reader", "Reject an unterminated quoted field in strict mode",
          "list(api(['\"unclosed'], strict=True))", "exception: csv.Error", "test.test_csv.Test_Csv.test_read_eof"),
    Probe("csv-restkey", "csv.DictReader", "Collect extra columns under the configured key",
          "list(api(['name', 'item,extra,more'], restkey='rest'))", "list: [{'name': 'item', 'rest': ['extra', 'more']}]",
          "test.test_csv.TestDictFields.test_read_long_with_rest"),

    Probe("itertools-pairwise", "itertools.pairwise", "Return overlapping pairs from a one-shot iterator",
          "list(api(iter([1, 2, 4, 8])))", "list: [(1, 2), (2, 4), (4, 8)]", "test.test_itertools.TestBasicOps.test_pairwise"),
    Probe("itertools-islice", "itertools.islice", "Advance the original iterator to the slice stop",
          "(list(api(items, 2, 7, 3)), next(items))", "tuple: ([2, 5], 7)",
          "test.test_itertools.TestBasicOps.test_islice", setup="items = iter(range(10))"),
    Probe("itertools-accumulate", "itertools.accumulate", "Include the initial value in an empty accumulation",
          "list(api([], initial=9))", "list: [9]", "test.test_itertools.TestBasicOps.test_accumulate"),
    Probe("itertools-groupby", "itertools.groupby", "Keep separate runs of the same group key",
          "[(key, ''.join(values)) for key, values in api('aabba')]", "list: [('a', 'aa'), ('b', 'bb'), ('a', 'a')]",
          "test.test_itertools.TestBasicOps.test_groupby"),

    # Threads must not lose updates, with or without a global lock.
    Probe("threading-append", "threading.Thread", "Append from several threads without losing items",
          "(len(items), sum(items))", "tuple: (40000, 199980000)",
          None,
          setup="""
              items = []

              def work():
                  for number in range(10000):
                      items.append(number)

              threads = [api(target=work) for _ in range(4)]
              for thread in threads:
                  thread.start()
              for thread in threads:
                  thread.join()
          """),
    Probe("threading-lock", "threading.Lock", "Protect a shared counter with a lock",
          "counter[0]", "int: 20000", None,
          setup="""
              lock = api()
              counter = [0]

              def work():
                  for _ in range(5000):
                      with lock:
                          counter[0] += 1

              threads = [module.Thread(target=work) for _ in range(4)]
              for thread in threads:
                  thread.start()
              for thread in threads:
                  thread.join()
          """),
    Probe("threading-local", "threading.local", "Keep thread-local values separate",
          "(state.value, seen)", "tuple: ('main', ['worker'])",
          None,
          setup="""
              state = api()
              state.value = 'main'
              seen = []

              def work():
                  state.value = 'worker'
                  seen.append(state.value)

              thread = module.Thread(target=work)
              thread.start()
              thread.join()
          """),

    Probe("asyncio-taskgroup", "asyncio.TaskGroup", "Wait for every child before leaving a task group",
          "module.run(main())", "tuple: (2, 8)", "test.test_asyncio.test_taskgroups.TestTaskGroup.test_taskgroup_01",
          setup="""
              async def double(n):
                  await module.sleep(0)
                  return n * 2

              async def main():
                  async with api() as tasks:
                      first = tasks.create_task(double(1))
                      second = tasks.create_task(double(4))
                  return first.result(), second.result()
          """),
    Probe("asyncio-cancel-sibling", "asyncio.TaskGroup", "Cancel a sibling when another child raises",
          "module.run(main())", "tuple: (True, True)", "test.test_asyncio.test_taskgroups.TestTaskGroup.test_cancel_children_on_child_error",
          setup="""
              async def main():
                  ready = module.Event()
                  cancelled = False
                  failed = False

                  async def sibling():
                      nonlocal cancelled
                      try:
                          ready.set()
                          await module.Event().wait()
                      finally:
                          cancelled = True

                  async def fail():
                      await ready.wait()
                      raise LookupError('child failed')

                  try:
                      async with api() as tasks:
                          tasks.create_task(sibling())
                          tasks.create_task(fail())
                  except* LookupError:
                      failed = True
                  return failed, cancelled
          """),
    Probe("asyncio-context", "asyncio.TaskGroup", "Pass an explicit context to a child task",
          "module.run(main())", "tuple: ('child', 'parent')",
          "test.test_asyncio.test_taskgroups.TestTaskGroup.test_taskgroup_task_context",
          setup="""
              from contextvars import Context, ContextVar
              label = ContextVar('label', default='parent')

              async def read():
                  return label.get()

              async def main():
                  context = Context()
                  context.run(label.set, 'child')
                  async with api() as tasks:
                      child = tasks.create_task(read(), context=context)
                  return child.result(), label.get()
          """),
    # Code often relies on CPython's memory management without knowing it: an object
    # freed at its last reference, a generator cleaned up when it is dropped.
    Probe("gc-last-reference", "weakref.ref", "Free an object as soon as its last reference goes away",
          "reference() is None", "bool: True", None,
          setup="""
              class Item:
                  pass
              item = Item()
              reference = api(item)
              del item
          """),
    Probe("gc-generator-dropped", "builtins.next", "Run the finally block of a generator dropped before its end",
          "steps", "list: ['start', 'cleanup']", None,
          setup="""
              steps = []
              def produce():
                  steps.append('start')
                  try:
                      yield 1
                  finally:
                      steps.append('cleanup')
              items = produce()
              api(items)
              del items
          """),
    Probe("gc-finalize", "weakref.finalize", "Run a finalizer once a collection frees the object",
          "calls", "list: ['done']", None,
          setup="""
              import gc
              class Item:
                  pass
              calls = []
              item = Item()
              api(item, calls.append, 'done')
              del item
              gc.collect()
          """),
    Probe("int-identity", "builtins.int", "Give equal large integers built separately distinct identities",
          "api('1000') is api('1000')", "bool: False", None),
    Probe("sys-getsizeof", "sys.getsizeof", "Report a larger size for a longer list",
          "isinstance(api([]), int) and api(list(range(100))) > api([])", "bool: True", None),
    # Mutation during iteration, which CPython detects.
    Probe("dict-resize-iteration", "builtins.iter", "Detect a dictionary resized while iterating over it",
          "next(keys)", "exception: RuntimeError", None,
          setup="""
              table = {'a': 1}
              keys = api(table)
              table['b'] = 2
          """),
    Probe("list-sort-mutation", "builtins.list.sort", "Detect a list mutated by its own sort key",
          "api(items, key=key)", "exception: ValueError", None,
          setup="""
              items = [3, 1, 2]
              def key(value):
                  items.append(value)
                  return value
          """),
    # Debuggers and coverage tools see the program through tracing.
    Probe("sys-settrace", "sys.settrace", "Report call, line and return events to a trace function",
          "events", "list: [('call', 'add'), ('line', 'add'), ('line', 'add'), ('return', 'add')]", None,
          setup="""
              events = []
              def trace(frame, event, argument):
                  events.append((event, frame.f_code.co_name))
                  return trace
              def add(a, b):
                  total = a + b
                  return total
              api(trace)
              add(1, 2)
              api(None)
          """),
    # Limits must raise an exception, not crash the interpreter.
    Probe("recursion-nested-repr", "builtins.repr", "Raise RecursionError for a deeply nested list",
          "api(nested)", "exception: RecursionError", None,
          setup="""
              nested = []
              for _ in range(1_000_000):
                  nested = [nested]
          """),
    Probe("int-max-str-digits", "builtins.int", "Limit the digits of a decimal string conversion",
          "api('1' * 5000)", "exception: ValueError", None),
    Probe("format-negative-zero", "builtins.format", "Turn negative zero into zero with the z option",
          "(api(-0.0001, 'z.1f'), api(-0.0001, '.1f'))", "tuple: ('0.0', '-0.0')", None),
    Probe("unicode-alias", "unicodedata.lookup", "Look up a character by its name alias",
          "ord(api('RS'))", "int: 30", None),
    Probe("unicode-alias-literal", "builtins.eval", "Accept a name alias in a string literal escape",
          r"""ord(api("'\\N{RS}'"))""", "int: 30", None),
    Probe("hashlib-blake2b-size", "hashlib.blake2b", "Produce a BLAKE2b digest of a requested size",
          "api(b'', digest_size=16).hexdigest()", "str: 'cae66941d9efbd404e4d88758ea67670'", None),
    Probe("deque-threads", "collections.deque", "Append to a deque from several threads without losing items",
          "len(items)", "int: 40000", None,
          setup="""
              import threading
              items = api()
              def work():
                  for number in range(10000):
                      items.append(number)
              threads = [threading.Thread(target=work) for _ in range(4)]
              for thread in threads:
                  thread.start()
              for thread in threads:
                  thread.join()
          """),
    Probe("sqlite-decltypes-expression", "sqlite3.connect", "Read a computed column when declared types are parsed",
          "connection.execute('select 1 + 1').fetchone()", "tuple: (2,)", None,
          setup="connection = api(':memory:', detect_types=module.PARSE_DECLTYPES)"),
    Probe("sqlite-converter", "sqlite3.register_converter", "Convert a column with the converter of its declared type",
          "connection.execute('select value from example').fetchone()", "tuple: ((1, 2),)", None,
          setup="""
              api('pair', lambda raw: tuple(int(part) for part in raw.split(b',')))
              connection = module.connect(':memory:', detect_types=module.PARSE_DECLTYPES)
              connection.execute('create table example (value pair)')
              connection.execute("insert into example values ('1,2')")
          """),
    Probe("asyncio-wait-for-timeout", "asyncio.wait_for", "Raise TimeoutError when the deadline passes",
          "module.run(main())",
          "str: 'timeout'", None,
          setup="""
              async def main():
                  try:
                      await api(module.sleep(10), 0.01)
                  except TimeoutError:
                      return 'timeout'
          """),
    Probe("asyncio-timeout-context", "asyncio.timeout", "Cancel the body of a timeout block at the deadline",
          "module.run(main())",
          "str: 'timeout'", None,
          setup="""
              async def main():
                  try:
                      async with api(0.01):
                          await module.sleep(10)
                  except TimeoutError:
                      return 'timeout'
          """),
    Probe("asyncio-gather-order", "asyncio.gather", "Return results in the order of the arguments",
          "module.run(main())",
          "list: ['slow', 'fast']", None,
          setup="""
              async def delayed(value, delay):
                  await module.sleep(delay)
                  return value

              async def main():
                  return await api(delayed('slow', 0.02), delayed('fast', 0))
          """),
    Probe("asyncio-gather-exceptions", "asyncio.gather", "Return an exception instead of raising it",
          "module.run(main())",
          "tuple: ('ValueError', 'ok')", None,
          setup="""
              async def fail():
                  raise ValueError('boom')

              async def main():
                  first, second = await api(fail(), module.sleep(0, 'ok'), return_exceptions=True)
                  return type(first).__name__, second
          """),
    Probe("asyncio-cancel", "asyncio.Task.cancel", "Cancel a pending task",
          "module.run(main())",
          "tuple: (True, True)", None,
          setup="""
              async def main():
                  task = module.create_task(module.sleep(10))
                  await module.sleep(0)
                  task.cancel()
                  try:
                      await task
                  except module.CancelledError:
                      return task.cancelled(), task.done()
          """),
    Probe("asyncio-queue", "asyncio.Queue", "Serve items in first-in, first-out order",
          "module.run(main())",
          "tuple: ([3, 1, 2], True)", None,
          setup="""
              async def main():
                  queue = api()
                  for item in (3, 1, 2):
                      queue.put_nowait(item)
                  return [await queue.get() for _ in range(3)], queue.empty()
          """),
    Probe("asyncio-queue-full", "asyncio.Queue.put_nowait", "Raise QueueFull on a full bounded queue",
          "module.run(main())",
          "exception: asyncio.QueueFull", None,
          setup="""
              async def main():
                  queue = module.Queue(maxsize=1)
                  queue.put_nowait(1)
                  queue.put_nowait(2)
          """),
    Probe("asyncio-event", "asyncio.Event", "Wake a waiter when the event is set",
          "module.run(main())",
          "tuple: (False, True, True)", None,
          setup="""
              async def main():
                  event = api()
                  waiter = module.create_task(event.wait())
                  await module.sleep(0)
                  before = waiter.done()
                  event.set()
                  await waiter
                  return before, waiter.done(), event.is_set()
          """),
    Probe("asyncio-semaphore", "asyncio.Semaphore", "Limit how many tasks hold a semaphore",
          "module.run(main())",
          "int: 2", None,
          setup="""
              async def main():
                  semaphore = api(2)
                  running = peak = 0

                  async def work():
                      nonlocal running, peak
                      async with semaphore:
                          running += 1
                          peak = max(peak, running)
                          await module.sleep(0.01)
                          running -= 1

                  await module.gather(*(work() for _ in range(5)))
                  return peak
          """),
    Probe("sqlite-executemany", "sqlite3.Connection.executemany", "Insert several rows and count them",
          "(connection.execute('select sum(n), count(*) from t').fetchone(), cursor.rowcount)",
          "tuple: ((6, 3), 3)", None,
          setup="""
              connection = module.connect(':memory:')
              connection.execute('create table t (n integer)')
              cursor = api(connection, 'insert into t values (?)', [(1,), (2,), (3,)])
          """),
    Probe("sqlite-lastrowid", "sqlite3.Cursor.lastrowid", "Report the row id of the last insert",
          "(connection.execute('insert into t (v) values (?)', ('b',)).lastrowid, connection.execute('select count(*) from t').fetchone()[0])",
          "tuple: (2, 2)", None,
          setup="""
              connection = module.connect(':memory:')
              connection.execute('create table t (id integer primary key, v text)')
              connection.execute('insert into t (v) values (?)', ('a',))
              api = connection.execute
          """),
    Probe("sqlite-context-commit", "sqlite3.Connection", "Commit the transaction when a with block succeeds",
          "connection.execute('select count(*) from t').fetchone()[0]",
          "int: 1", None,
          setup="""
              connection = api(':memory:')
              connection.execute('create table t (n integer)')
              with connection:
                  connection.execute('insert into t values (1)')
              try:
                  with connection:
                      connection.execute('insert into t values (2)')
                      raise RuntimeError
              except RuntimeError:
                  pass
          """),
    Probe("sqlite-aggregate", "sqlite3.Connection.create_aggregate", "Register a Python aggregate",
          "connection.execute('select total(v) from t').fetchone()",
          "tuple: (9,)", None,
          setup="""
              class Total:
                  def __init__(self):
                      self.value = 0

                  def step(self, value):
                      self.value += value

                  def finalize(self):
                      return self.value

              connection = module.connect(':memory:')
              api = connection.create_aggregate
              api('total', 1, Total)
              connection.execute('create table t (v integer)')
              connection.executemany('insert into t values (?)', [(4,), (5,)])
          """),
    Probe("sqlite-text-factory", "sqlite3.Connection.text_factory", "Return TEXT columns as bytes with a text factory",
          'connection.execute("select \'abc\'").fetchone()',
          "tuple: (b'abc',)", None,
          setup="""
              connection = module.connect(':memory:')
              connection.text_factory = bytes
              api = connection.execute
          """),
    Probe("ssl-cert-time", "ssl.cert_time_to_seconds", "Convert a certificate time to seconds",
          "api('Jan  5 09:34:43 2018 GMT')",
          "int: 1515144883", None),
    Probe("ssl-pem-der", "ssl.DER_cert_to_PEM_cert", "Round-trip a certificate between DER and PEM",
          "(pem.splitlines()[0], pem.splitlines()[-1], module.PEM_cert_to_DER_cert(pem) == der)",
          "tuple: ('-----BEGIN CERTIFICATE-----', '-----END CERTIFICATE-----', True)", None,
          setup="""
              der = bytes(range(64))
              pem = api(der)
          """),
    Probe("ssl-protocol-constants", "ssl.SSLContext", "Create a server context that does not verify peers",
          "(context.verify_mode == module.CERT_NONE, context.check_hostname)",
          "tuple: (True, False)", None,
          setup="context = api(module.PROTOCOL_TLS_SERVER)"),
    Probe("zoneinfo-fixed-offset", "zoneinfo.ZoneInfo.from_file", "Apply a fixed offset and abbreviation from a TZif file",
          "(moment.utcoffset() == timedelta(hours=5, minutes=30), moment.tzname(), moment.dst() == timedelta(0))",
          "tuple: (True, 'IST', True)", None,
          setup=r"""
              from datetime import datetime, timedelta
              from io import BytesIO
              from struct import pack

              header = b'TZif' + bytes(16) + pack('>6I', 0, 0, 0, 0, 1, 4)
              zone = api(BytesIO(header + pack('>iBB', 19800, 0, 0) + b'IST\0'), key='Example/Fixed')
              moment = datetime(2024, 1, 1, tzinfo=zone)
          """),
    Probe("zoneinfo-key", "zoneinfo.ZoneInfo.from_file", "Keep the key given to a file-based zone",
          "(zone.key, str(zone))",
          "tuple: ('Example/Fixed', 'Example/Fixed')", None,
          setup=r"""
              from datetime import datetime, timedelta
              from io import BytesIO
              from struct import pack

              header = b'TZif' + bytes(16) + pack('>6I', 0, 0, 0, 0, 1, 4)
              zone = api(BytesIO(header + pack('>iBB', 19800, 0, 0) + b'IST\0'), key='Example/Fixed')
          """),
    Probe("zoneinfo-invalid-key", "zoneinfo.ZoneInfo", "Reject a key that leaves the zone directory",
          "api('../zoneinfo')",
          "exception: ValueError", None),
    Probe("zoneinfo-not-found", "zoneinfo.ZoneInfo", "Raise ZoneInfoNotFoundError for an unknown zone",
          "api('Nowhere/Nothing')",
          "exception: zoneinfo.ZoneInfoNotFoundError", None),
    Probe("decimal-sqrt", "decimal.Decimal.sqrt", "Round a square root to the context precision",
          "str(api(module.Decimal(2)))",
          "str: '1.414213562373095048801688724'", None),
    Probe("decimal-normalize", "decimal.Decimal.normalize", "Strip trailing zeros from a coefficient",
          "(str(api(module.Decimal('120.00'))), str(module.Decimal('0.0000').normalize()))",
          "tuple: ('1.2E+2', '0')", None),
    Probe("decimal-as-tuple", "decimal.Decimal.as_tuple", "Describe a decimal as sign, digits and exponent",
          "tuple(api(module.Decimal('-3.140')))",
          "tuple: (1, (3, 1, 4, 0), -3)", None),
    Probe("decimal-divide-zero", "decimal.Decimal.__truediv__", "Raise DivisionByZero for a nonzero dividend",
          "api(module.Decimal(1), module.Decimal(0))",
          "exception: decimal.DivisionByZero", None,
          setup="api = lambda a, b: a / b"),
    Probe("decimal-nan-compare", "decimal.Decimal.__lt__", "Reject an ordering comparison with a NaN",
          "api(module.Decimal('NaN'), 1)",
          "exception: decimal.InvalidOperation", None,
          setup="api = lambda a, b: a < b"),
    Probe("fractions-limit", "fractions.Fraction.limit_denominator", "Find the closest fraction with a small denominator",
          "str(api(module.Fraction('3.1415926535897932'), 1000))",
          "str: '355/113'", None,
          setup="api = lambda value, limit: value.limit_denominator(limit)"),
    Probe("fractions-str", "fractions.Fraction", "Reduce a fraction to lowest terms",
          "(str(api(6, 4)), str(api('0.75')), str(api(1, 3) + api(1, 6)))",
          "tuple: ('3/2', '3/4', '1/2')", None),
    Probe("statistics-multimode", "statistics.multimode", "List every most common value in first-seen order",
          "api('aabbccd')",
          "list: ['a', 'b', 'c']", None),
    Probe("statistics-median", "statistics.median", "Average the two middle values of an even sample",
          "(api([1, 3, 5, 7]), module.median_low([1, 3, 5, 7]), module.median_high([1, 3, 5, 7]))",
          "tuple: (4.0, 3, 5)", None),
    Probe("shlex-split", "shlex.split", "Split a command line with quotes and escapes",
          'api(\'a \\\'b c\\\' "d e" f\\\\ g\')',
          "list: ['a', 'b c', 'd e', 'f g']", None),
    Probe("shlex-quote", "shlex.quote", "Quote a string for a POSIX shell",
          '(api(\'a b\'), api(\'safe\'), api("it\'s"))',
          'tuple: ("\'a b\'", \'safe\', \'\\\'it\\\'"\\\'"\\\'s\\\'\')', None),
    Probe("textwrap-shorten", "textwrap.shorten", "Collapse whitespace and truncate with a placeholder",
          "(api('Hello  world!', width=12), api('Hello world!', width=11))",
          "tuple: ('Hello world!', 'Hello [...]')", None),
    Probe("textwrap-dedent", "textwrap.dedent", "Remove the common leading whitespace",
          "api('  a\\n    b\\n  c')",
          "str: 'a\\n  b\\nc'", None),
    Probe("heapq-merge", "heapq.merge", "Merge sorted inputs lazily",
          "list(api([1, 4, 7], [2, 5], [0, 9]))",
          "list: [0, 1, 2, 4, 5, 7, 9]", None),
    Probe("heapq-nlargest", "heapq.nlargest", "Pick the largest items with a key",
          "api(2, ['aaa', 'b', 'cc', 'dddd'], key=len)",
          "list: ['dddd', 'aaa']", None),
    Probe("bisect-key", "bisect.bisect_left", "Search with a key function",
          "(api(['a', 'bb', 'ccc'], 2, key=len), module.bisect_right(['a', 'bb', 'ccc'], 2, key=len))",
          "tuple: (1, 2)", None),
    Probe("functools-cache-info", "functools.lru_cache", "Count cache hits and misses",
          "tuple(square.cache_info())",
          "tuple: (2, 3, 2, 2)", None,
          setup="""
              @api(maxsize=2)
              def square(n):
                  return n * n

              for n in (1, 2, 1, 3, 1):
                  square(n)
          """),
    Probe("functools-singledispatch", "functools.singledispatch", "Dispatch on the type of the first argument",
          "(describe(1), describe(True), describe('x'), describe(2.5))",
          "tuple: ('int', 'int', 'str', 'object')", None,
          setup="""
              @api
              def describe(value):
                  return 'object'

              @describe.register
              def _(value: int):
                  return 'int'

              @describe.register(str)
              def _(value):
                  return 'str'
          """),
    Probe("contextlib-exitstack", "contextlib.ExitStack", "Call registered callbacks in reverse order",
          "order",
          "list: ['second', 'first']", None,
          setup="""
              order = []
              with api() as stack:
                  stack.callback(order.append, 'first')
                  stack.callback(order.append, 'second')
          """),
    Probe("uuid-uuid5", "uuid.uuid5", "Derive a name-based UUID",
          "str(api(module.NAMESPACE_DNS, 'python.org'))",
          "str: '886313e1-3b8a-5372-9b90-0c9aee199e5d'", None),
    Probe("ipaddress-network", "ipaddress.ip_network", "Count addresses and hosts of an IPv4 network",
          "(network.num_addresses, len(list(network.hosts())), str(network.broadcast_address), str(network.netmask))",
          "tuple: (16, 14, '192.0.2.15', '255.255.255.240')", None,
          setup="network = api('192.0.2.0/28')"),
    Probe("tomllib-loads", "tomllib.loads", "Parse tables, arrays and typed values",
          'api(\'a = 1\\nb = [1.5, "x"]\\n[t]\\nc = true\')',
          "dict: {'a': 1, 'b': [1.5, 'x'], 't': {'c': True}}", None),
    Probe("graphlib-order", "graphlib.TopologicalSorter", "Order nodes after their predecessors",
          "list(sorter.static_order())",
          "list: ['a', 'b', 'c']", None,
          setup="sorter = api({'c': {'a', 'b'}, 'b': {'a'}})"),
    Probe("string-template", "string.Template.safe_substitute", "Leave unknown placeholders in place",
          "api(module.Template('$a and ${b} and $c'), a=1, b=2)",
          "str: '1 and 2 and $c'", None,
          setup="api = lambda template, **values: template.safe_substitute(**values)"),
    Probe("operator-itemgetter", "operator.itemgetter", "Fetch several items at once",
          "(api(1)([4, 5, 6]), api(0, 2)([4, 5, 6]), api('k')({'k': 'v'}))",
          "tuple: (5, (4, 6), 'v')", None),
    Probe("collections-counter", "collections.Counter", "Count items and list the most common",
          "(counter.most_common(2), counter['z'], sorted((counter - module.Counter('aa')).items()))",
          "tuple: ([('a', 5), ('b', 2)], 0, [('a', 3), ('b', 2), ('c', 1), ('d', 1), ('r', 2)])", None,
          setup="counter = api('abracadabra')"),
)


# Documentation that states each expected result, relative to the library documentation root. A case
# stays unclassified when the documentation is silent or ambiguous about it.
CONTRACTS = {
    "json-empty": ("stdlib_spec", "json.html#json-to-py-table"),
    "json-whitespace": ("stdlib_spec", "json.html#standard-compliance-and-interoperability"),
    "json-extra-data": ("stdlib_spec", "json.html#json.loads"),
    "json-unicode": ("stdlib_spec", "json.html#standard-compliance-and-interoperability"),
    "json-parse-int": ("stdlib_spec", "json.html#json.load"),
    "json-separators": ("stdlib_spec", "json.html#json.dump"),
    "struct-pack": ("stdlib_spec", "struct.html#byte-order-size-and-alignment"),
    "struct-unpack": ("stdlib_spec", "struct.html#byte-order-size-and-alignment"),
    "struct-calcsize": ("stdlib_spec", "struct.html#format-characters"),
    "struct-unpack-from": ("stdlib_spec", "struct.html#struct.unpack_from"),
    # struct.error is documented as raised "on various occasions", not for unknown codes.
    "struct-invalid-format": ("unclassified", None),
    "struct-iter": ("stdlib_spec", "struct.html#struct.iter_unpack"),
    "binascii-hex": ("stdlib_spec", "binascii.html#binascii.hexlify"),
    "binascii-unhex": ("stdlib_spec", "binascii.html#binascii.unhexlify"),
    "binascii-odd-hex": ("stdlib_spec", "binascii.html#binascii.unhexlify"),
    "binascii-base64-decode": ("stdlib_spec", "binascii.html#binascii.a2b_base64"),
    "binascii-base64-newline": ("stdlib_spec", "binascii.html#binascii.b2a_base64"),
    "binascii-crc32": ("stdlib_spec", "binascii.html#binascii.crc32"),
    "binascii-crc-hqx": ("stdlib_spec", "binascii.html#binascii.crc_hqx"),
    "math-sqrt": ("stdlib_spec", "math.html#math.sqrt"),
    "math-sqrt-negative": ("stdlib_spec", "math.html#special-functions"),
    "math-floor": ("stdlib_spec", "math.html#math.floor"),
    "math-nan": ("stdlib_spec", "math.html#math.isnan"),
    "math-isclose": ("stdlib_spec", "math.html#math.isclose"),
    "math-gcd": ("stdlib_spec", "math.html#math.gcd"),
    "re-atomic": ("stdlib_spec", "re.html#regular-expression-syntax"),
    "re-possessive": ("stdlib_spec", "re.html#regular-expression-syntax"),
    "re-unicode-fold": ("stdlib_spec", "re.html#re.IGNORECASE"),
    "re-ascii-fold": ("stdlib_spec", "re.html#re.IGNORECASE"),
    "re-conditional": ("stdlib_spec", "re.html#regular-expression-syntax"),
    "re-lookbehind": ("stdlib_spec", "re.html#regular-expression-syntax"),
    "decimal-half-even": ("stdlib_spec", "decimal.html#decimal.Decimal.quantize"),
    "decimal-context": ("stdlib_spec", "decimal.html#decimal.localcontext"),
    "decimal-trap": ("stdlib_spec", "decimal.html#signals"),
    "decimal-flags": ("stdlib_spec", "decimal.html#signals"),
    "zlib-eof": ("stdlib_spec", "zlib.html#zlib.Decompress.eof"),
    "zlib-unused": ("stdlib_spec", "zlib.html#zlib.Decompress.unused_data"),
    "zlib-max-length": ("stdlib_spec", "zlib.html#zlib.Decompress.decompress"),
    "zlib-dictionary": ("stdlib_spec", "zlib.html#zlib.compressobj"),
    "zlib-window": ("stdlib_spec", "zlib.html#zlib.compressobj"),
    "sqlite-rollback": ("stdlib_spec", "sqlite3.html#sqlite3.Connection.in_transaction"),
    "sqlite-binding": ("stdlib_spec", "sqlite3.html#sqlite3-placeholders"),
    "sqlite-row": ("stdlib_spec", "sqlite3.html#sqlite3.Row"),
    "sqlite-unique": ("stdlib_spec", "sqlite3.html#sqlite3.IntegrityError"),
    "sqlite-blob": ("stdlib_spec", "sqlite3.html#sqlite3.Connection.blobopen"),
    "sqlite-function": ("stdlib_spec", "sqlite3.html#sqlite3.Connection.create_function"),
    "ssl-bio-pending": ("stdlib_spec", "ssl.html#ssl.MemoryBIO.pending"),
    "ssl-bio-eof": ("stdlib_spec", "ssl.html#ssl.MemoryBIO.eof"),
    "ssl-client-policy": ("stdlib_spec", "ssl.html#ssl.PROTOCOL_TLS_CLIENT"),
    "ssl-client-hostname": ("stdlib_spec", "ssl.html#ssl.SSLObject"),
    # mmap.move() is documented as a copy, without saying how overlapping ranges behave.
    "mmap-overlap": ("cpython_behavior", None),
    # mmap.close() documents ValueError for later calls, not BufferError for exported buffers.
    "mmap-memoryview": ("cpython_behavior", None),
    "mmap-slice": ("stdlib_spec", "mmap.html#module-mmap"),
    "mmap-seek": ("stdlib_spec", "mmap.html#mmap.mmap.seek"),
    "codecs-split-utf8": ("stdlib_spec", "codecs.html#codecs.IncrementalDecoder.decode"),
    "codecs-truncated-utf8": ("stdlib_spec", "codecs.html#codecs.IncrementalDecoder.decode"),
    "codecs-surrogateescape": ("stdlib_spec", "codecs.html#error-handlers"),
    "codecs-bom": ("stdlib_spec", "codecs.html#encodings-and-unicode"),
    "datetime-offset": ("stdlib_spec", "datetime.html#datetime.datetime.fromisoformat"),
    "datetime-utc": ("stdlib_spec", "datetime.html#datetime.datetime.fromisoformat"),
    "datetime-invalid-date": ("stdlib_spec", "datetime.html#datetime.date.fromisoformat"),
    "zoneinfo-fold": ("stdlib_spec", "zoneinfo.html#using-zoneinfo"),
    "csv-multiline": ("stdlib_spec", "csv.html#csv.reader"),
    # The csv documentation does not mention NUL characters in fields.
    "csv-nul": ("unclassified", None),
    "csv-strict": ("stdlib_spec", "csv.html#csv.Dialect.strict"),
    "csv-restkey": ("stdlib_spec", "csv.html#csv.DictReader"),
    # The documentation does not say how far islice() advances the source iterator.
    "itertools-islice": ("unclassified", None),
    "itertools-accumulate": ("stdlib_spec", "itertools.html#itertools.accumulate"),
    "itertools-groupby": ("stdlib_spec", "itertools.html#itertools.groupby"),
    # Python 3.12 documents no thread safety for list.append().
    "threading-append": ("cpython_behavior", None),
    "threading-lock": ("stdlib_spec", "threading.html#lock-objects"),
    "threading-local": ("stdlib_spec", "threading.html#thread-local-data"),
    "asyncio-taskgroup": ("stdlib_spec", "asyncio-task.html#task-groups"),
    "asyncio-cancel-sibling": ("stdlib_spec", "asyncio-task.html#task-groups"),
    "asyncio-context": ("stdlib_spec", "asyncio-task.html#asyncio.TaskGroup.create_task"),
    # The data model calls reference counting a CPython implementation detail: other
    # implementations free objects, and finalize generators, at a later collection.
    "gc-last-reference": ("cpython_behavior", None),
    "gc-generator-dropped": ("cpython_behavior", None),
    "gc-finalize": ("stdlib_spec", "weakref.html#weakref.finalize"),
    # The language only promises that equal integers compare equal, not their identity.
    "int-identity": ("cpython_behavior", None),
    "sys-getsizeof": ("stdlib_spec", "sys.html#sys.getsizeof"),
    # Dictionary views "may raise a RuntimeError or fail to iterate over all entries".
    "dict-resize-iteration": ("cpython_behavior", None),
    # A CPython implementation detail: the effect of mutating a list during a sort is undefined.
    "list-sort-mutation": ("cpython_behavior", None),
    # A CPython implementation detail: settrace() "may not be available in all Python implementations".
    "sys-settrace": ("cpython_behavior", None),
    "recursion-nested-repr": ("stdlib_spec", "exceptions.html#RecursionError"),
    "int-max-str-digits": ("stdlib_spec", "stdtypes.html#int-max-str-digits"),
    "format-negative-zero": ("stdlib_spec", "string.html#format-specification-mini-language"),
    "unicode-alias": ("stdlib_spec", "unicodedata.html#unicodedata.lookup"),
    "unicode-alias-literal": ("language_spec", "../reference/lexical_analysis.html#escape-sequences"),
    "hashlib-blake2b-size": ("stdlib_spec", "hashlib.html#hashlib.blake2b"),
    # Deques "support thread-safe, memory efficient appends and pops from either side".
    "deque-threads": ("stdlib_spec", "collections.html#collections.deque"),
    "sqlite-decltypes-expression": ("stdlib_spec", "sqlite3.html#sqlite3.PARSE_DECLTYPES"),
    "sqlite-converter": ("stdlib_spec", "sqlite3.html#sqlite3.register_converter"),
    "asyncio-wait-for-timeout": ("stdlib_spec", "asyncio-task.html#asyncio.wait_for"),
    "asyncio-timeout-context": ("stdlib_spec", "asyncio-task.html#asyncio.timeout"),
    "asyncio-gather-order": ("stdlib_spec", "asyncio-task.html#asyncio.gather"),
    "asyncio-gather-exceptions": ("stdlib_spec", "asyncio-task.html#asyncio.gather"),
    "asyncio-cancel": ("stdlib_spec", "asyncio-task.html#asyncio.Task.cancel"),
    "asyncio-queue": ("stdlib_spec", "asyncio-queue.html#asyncio.Queue"),
    "asyncio-queue-full": ("stdlib_spec", "asyncio-queue.html#asyncio.Queue.put_nowait"),
    "asyncio-event": ("stdlib_spec", "asyncio-sync.html#asyncio.Event"),
    "asyncio-semaphore": ("stdlib_spec", "asyncio-sync.html#asyncio.Semaphore"),
    "sqlite-executemany": ("stdlib_spec", "sqlite3.html#sqlite3.Cursor.executemany"),
    "sqlite-lastrowid": ("stdlib_spec", "sqlite3.html#sqlite3.Cursor.lastrowid"),
    "sqlite-context-commit": ("stdlib_spec", "sqlite3.html#sqlite3-connection-context-manager"),
    "sqlite-aggregate": ("stdlib_spec", "sqlite3.html#sqlite3.Connection.create_aggregate"),
    "sqlite-text-factory": ("stdlib_spec", "sqlite3.html#sqlite3.Connection.text_factory"),
    "ssl-cert-time": ("stdlib_spec", "ssl.html#ssl.cert_time_to_seconds"),
    "ssl-pem-der": ("stdlib_spec", "ssl.html#ssl.DER_cert_to_PEM_cert"),
    "ssl-protocol-constants": ("stdlib_spec", "ssl.html#ssl.SSLContext"),
    "zoneinfo-fixed-offset": ("stdlib_spec", "zoneinfo.html#zoneinfo.ZoneInfo.from_file"),
    "zoneinfo-key": ("stdlib_spec", "zoneinfo.html#zoneinfo.ZoneInfo.key"),
    "zoneinfo-invalid-key": ("stdlib_spec", "zoneinfo.html#zoneinfo.ZoneInfo"),
    "zoneinfo-not-found": ("stdlib_spec", "zoneinfo.html#zoneinfo.ZoneInfoNotFoundError"),
    "decimal-sqrt": ("stdlib_spec", "decimal.html#decimal.Decimal.sqrt"),
    "decimal-normalize": ("stdlib_spec", "decimal.html#decimal.Decimal.normalize"),
    "decimal-as-tuple": ("stdlib_spec", "decimal.html#decimal.Decimal.as_tuple"),
    "decimal-divide-zero": ("stdlib_spec", "decimal.html#decimal.DivisionByZero"),
    "decimal-nan-compare": ("stdlib_spec", "decimal.html#special-values"),
    "fractions-limit": ("stdlib_spec", "fractions.html#fractions.Fraction.limit_denominator"),
    "fractions-str": ("stdlib_spec", "fractions.html#fractions.Fraction"),
    "statistics-multimode": ("stdlib_spec", "statistics.html#statistics.multimode"),
    "statistics-median": ("stdlib_spec", "statistics.html#statistics.median"),
    "shlex-split": ("stdlib_spec", "shlex.html#shlex.split"),
    "shlex-quote": ("stdlib_spec", "shlex.html#shlex.quote"),
    "textwrap-shorten": ("stdlib_spec", "textwrap.html#textwrap.shorten"),
    "textwrap-dedent": ("stdlib_spec", "textwrap.html#textwrap.dedent"),
    "heapq-merge": ("stdlib_spec", "heapq.html#heapq.merge"),
    "heapq-nlargest": ("stdlib_spec", "heapq.html#heapq.nlargest"),
    "bisect-key": ("stdlib_spec", "bisect.html#bisect.bisect_left"),
    "functools-cache-info": ("stdlib_spec", "functools.html#functools.lru_cache"),
    "functools-singledispatch": ("stdlib_spec", "functools.html#functools.singledispatch"),
    "contextlib-exitstack": ("stdlib_spec", "contextlib.html#contextlib.ExitStack"),
    "uuid-uuid5": ("stdlib_spec", "uuid.html#uuid.uuid5"),
    "ipaddress-network": ("stdlib_spec", "ipaddress.html#ipaddress.ip_network"),
    "tomllib-loads": ("stdlib_spec", "tomllib.html#tomllib.loads"),
    "graphlib-order": ("stdlib_spec", "graphlib.html#graphlib.TopologicalSorter.static_order"),
    "string-template": ("stdlib_spec", "string.html#string.Template.safe_substitute"),
    "operator-itemgetter": ("stdlib_spec", "operator.html#operator.itemgetter"),
    "itertools-pairwise": ("stdlib_spec", "itertools.html#itertools.pairwise"),
    "collections-counter": ("stdlib_spec", "collections.html#collections.Counter"),
}


# These individual upstream methods exercise public behavior. JSON's upstream
# fixtures explicitly use the pure-Python backend. The portable probes use the
# default module on every runtime, with no forced backend.
UPSTREAM = {
    "json": (
        "test.test_json.test_decode.TestPyDecode.test_empty_objects",
        "test.test_json.test_decode.TestPyDecode.test_float",
        "test.test_json.test_decode.TestPyDecode.test_object_pairs_hook",
        "test.test_json.test_unicode.TestPyUnicode.test_big_unicode_decode",
        "test.test_json.test_separators.TestPySeparators.test_separators",
        "test.test_json.test_fail.TestPyFail.test_extra_data",
        "test.test_json.test_scanstring.TestPyScanstring.test_bad_escapes",
        "test.test_json.test_float.TestPyFloat.test_allow_nan",
    ),
    "struct": (
        "test.test_struct.StructTest.test_calcsize",
        "test.test_struct.StructTest.test_transitiveness",
        "test.test_struct.StructTest.test_unpack_from",
        "test.test_struct.StructTest.test_pack_into",
        "test.test_struct.UnpackIteratorTest.test_module_func",
        "test.test_struct.StructTest.test_new_features",
    ),
    "binascii": (
        "test.test_binascii.BinASCIITest.test_base64valid",
        "test.test_binascii.BinASCIITest.test_hex",
        "test.test_binascii.BinASCIITest.test_crc32",
        "test.test_binascii.BinASCIITest.test_crc_hqx",
        "test.test_binascii.BinASCIITest.test_b2a_base64_newline",
    ),
    "math": (
        "test.test_math.MathTests.testSqrt",
        "test.test_math.MathTests.testFloor",
        "test.test_math.MathTests.testIsnan",
        "test.test_math.MathTests.testGcd",
        "test.test_math.IsCloseTests.test_near_zero",
    ),
    "re": (
        "test.test_re.ReTests.test_fullmatch_atomic_grouping",
        "test.test_re.ReTests.test_fullmatch_possessive_quantifiers",
        "test.test_re.ReTests.test_ignore_case_range",
        "test.test_re.ReTests.test_re_groupref_exists",
        "test.test_re.ReTests.test_lookbehind",
    ),
    "decimal": (
        "test.test_decimal.PyContextAPItests.test_quantize",
        "test.test_decimal.PyContextWithStatement.test_nested_with_statements",
        "test.test_decimal.PyContextWithStatement.test_local_context_kwargs_does_not_overwrite_existing_argument",
        "test.test_decimal.PyExplicitConstructionTest.test_explicit_from_float",
        "test.test_decimal.PyFormatTest.test_formatting",
        "test.test_decimal.PyArithmeticOperatorsTest.test_nan_comparisons",
        "test.test_decimal.PyUsabilityTest.test_tonum_methods",
    ),
    "zlib": (
        "test.test_zlib.CompressObjectTestCase.test_decompress_eof_incomplete_stream",
        "test.test_zlib.CompressObjectTestCase.test_decompress_unused_data",
        "test.test_zlib.CompressObjectTestCase.test_decompressmaxlen",
        "test.test_zlib.CompressObjectTestCase.test_dictionary_streaming",
        "test.test_zlib.CompressObjectTestCase.test_decompress_raw_with_dictionary",
        "test.test_zlib.ChecksumTestCase.test_penguins",
    ),
    "sqlite3": (
        "test.test_sqlite3.test_factory.RowFactoryTests.test_sqlite_row_as_dict",
        "test.test_sqlite3.test_factory.RowFactoryTests.test_sqlite_row_index_unicode",
        "test.test_sqlite3.test_factory.RowFactoryTests.test_sqlite_row_slice",
        "test.test_sqlite3.test_backup.BackupTests.test_simple",
        "test.test_sqlite3.test_backup.BackupTests.test_progress",
    ),
    "ssl": (
        "test.test_ssl.MemoryBIOTests.test_pending",
        "test.test_ssl.MemoryBIOTests.test_eof",
        "test.test_ssl.ContextTests.test_context_client_server",
        "test.test_ssl.MemoryBIOTests.test_buffer_types",
    ),
    "mmap": (
        "test.test_mmap.MmapTests.test_move",
        "test.test_mmap.MmapTests.test_extended_getslice",
        "test.test_mmap.MmapTests.test_extended_set_del_slice",
        "test.test_mmap.MmapTests.test_context_manager",
        "test.test_mmap.MmapTests.test_find_end",
    ),
    "codecs": (
        "test.test_codecs.UTF8Test.test_partial",
        "test.test_codecs.UTF8Test.test_decode_error",
        "test.test_codecs.SurrogateEscapeTest.test_utf8",
        "test.test_codecs.UTF8SigTest.test_partial",
        "test.test_codecs.UTF16Test.test_partial",
        "test.test_codecs.PunycodeTest.test_decode",
        "test.test_codecs.IDNACodecTest.test_builtin_encode",
    ),
    "datetime": (
        "test.datetimetester.TestDateTime.test_fromisoformat_timezone",
        "test.datetimetester.TestDateTime.test_fromisoformat_utc",
        "test.datetimetester.TestDate.test_fromisoformat_fails",
        "test.datetimetester.TestTimeDelta.test_computations",
        "test.datetimetester.TestDateTime.test_strftime_with_bad_tzname_replace",
        "test.datetimetester.TestTimeZone.test_fromutc",
    ),
    "csv": (
        "test.test_csv.Test_Csv.test_roundtrip_quoteed_newlines",
        "test.test_csv.Test_Csv.test_read_nul",
        "test.test_csv.Test_Csv.test_read_eof",
        "test.test_csv.TestDictFields.test_read_long_with_rest",
        "test.test_csv.TestDialectExcel.test_quoted_nl",
        "test.test_csv.TestSniffer.test_sniff",
    ),
    "itertools": (
        "test.test_itertools.TestBasicOps.test_pairwise",
        "test.test_itertools.TestBasicOps.test_islice",
        "test.test_itertools.TestExamples.test_accumulate",
        "test.test_itertools.TestExamples.test_groupby",
        "test.test_itertools.TestBasicOps.test_permutations",
        "test.test_itertools.TestBasicOps.test_tee",
    ),
    "asyncio": (
        "test.test_asyncio.test_taskgroups.TestTaskGroup.test_taskgroup_01",
        "test.test_asyncio.test_taskgroups.TestTaskGroup.test_cancel_children_on_child_error",
        "test.test_asyncio.test_taskgroups.TestTaskGroup.test_taskgroup_task_context",
        "test.test_asyncio.test_queues.PriorityQueueTests.test_order",
        "test.test_asyncio.test_timeouts.TimeoutTests.test_nested_timeouts",
    ),
    "fractions": (
        "test.test_fractions.FractionTest.testFromString",
        "test.test_fractions.FractionTest.testLimitDenominator",
        "test.test_fractions.FractionTest.testArithmetic",
        "test.test_fractions.FractionTest.testRound",
        "test.test_fractions.FractionTest.testMixedArithmetic",
    ),
    "statistics": (
        "test.test_statistics.TestQuantiles.test_specific_cases",
        "test.test_statistics.TestLinearRegression.test_results",
        "test.test_statistics.TestNormalDistPython.test_inv_cdf",
        "test.test_statistics.TestGeometricMean.test_basics",
        "test.test_statistics.TestMedianGrouped.test_interval",
    ),
    "heapq": (
        "test.test_heapq.TestHeapPython.test_merge_stability",
        "test.test_heapq.TestHeapPython.test_nsmallest",
        "test.test_heapq.TestErrorHandlingPython.test_cmp_err",
    ),
    "bisect": (
        "test.test_bisect.TestBisectPython.test_lookups_with_key_function",
        "test.test_bisect.TestInsortPython.test_vsBuiltinSort",
        "test.test_bisect.TestDocExamplePython.test_grades",
    ),
    "collections": (
        "test.test_collections.TestCounter.test_multiset_operations",
        "test.test_collections.TestCounter.test_total",
        "test.test_collections.TestChainMap.test_union_operators",
        "test.test_collections.TestNamedTuple.test_defaults",
        "test.test_collections.TestCollectionABCs.test_Set_interoperability_with_real_sets",
        "test.test_ordered_dict.PurePythonOrderedDictTests.test_copying",
        "test.test_ordered_dict.PurePythonOrderedDictTests.test_detect_deletion_during_iteration",
        "test.test_ordered_dict.PurePythonOrderedDictTests.test_468",
        "test.test_deque.TestBasic.test_rotate",
        "test.test_deque.TestBasic.test_comparisons",
        "test.test_defaultdict.TestDefaultDict.test_union",
        "test.test_defaultdict.TestDefaultDict.test_missing",
        "test.test_userdict.UserDictTest.test_missing",
        "test.test_userlist.UserListTest.test_getslice",
        "test.test_userstring.UserStringTest.test_rmod",
    ),
    "base64": (
        "test.test_base64.BaseXYTestCase.test_RFC4648_test_cases",
        "test.test_base64.BaseXYTestCase.test_b32decode_casefold",
        "test.test_base64.BaseXYTestCase.test_a85encode",
        "test.test_base64.BaseXYTestCase.test_b85decode",
        "test.test_base64.BaseXYTestCase.test_b64decode_invalid_chars",
    ),
    "difflib": (
        "test.test_difflib.TestWithAscii.test_one_insert",
        "test.test_difflib.TestAutojunk.test_one_insert_homogenous_sequence",
        "test.test_difflib.TestSFbugs.test_ratio_for_null_seqn",
        "test.test_difflib.TestOutputFormat.test_range_format_unified",
        "test.test_difflib.TestFindLongest.test_longest_match_with_popular_chars",
    ),
    "shlex": (
        "test.test_shlex.ShlexTest.testSplitPosix",
        "test.test_shlex.ShlexTest.testQuote",
        "test.test_shlex.ShlexTest.testJoinRoundtrip",
        "test.test_shlex.ShlexTest.testPunctuationWithPosix",
    ),
    "urllib.parse": (
        "test.test_urlparse.UrlParseTestCase.test_RFC3986",
        "test.test_urlparse.UrlParseTestCase.test_RFC2732",
        "test.test_urlparse.UrlParseTestCase.test_qsl",
        "test.test_urlparse.UrlParseTestCase.test_urldefrag",
        "test.test_urlparse.UrlParseTestCase.test_parse_qsl_separator",
    ),
    "random": (
        "test.test_random.MersenneTwister_TestBasicOps.test_guaranteed_stable",
        "test.test_random.MersenneTwister_TestBasicOps.test_referenceImplementation",
        "test.test_random.MersenneTwister_TestBasicOps.test_strong_reference_implementation",
        "test.test_random.MersenneTwister_TestBasicOps.test_choices_algorithms",
        "test.test_random.MersenneTwister_TestBasicOps.test_long_seed",
    ),
    "graphlib": (
        "test.test_graphlib.TestTopologicalSort.test_simple_cases",
        "test.test_graphlib.TestTopologicalSort.test_cycle",
        "test.test_graphlib.TestTopologicalSort.test_done",
        "test.test_graphlib.TestTopologicalSort.test_graph_with_iterables",
    ),
    "copy": (
        "test.test_copy.TestCopy.test_deepcopy_reflexive_list",
        "test.test_copy.TestCopy.test_copy_reduce_ex",
        "test.test_copy.TestCopy.test_deepcopy_inst_getstate_setstate",
        "test.test_copy.TestCopy.test_deepcopy_weakkeydict",
    ),
    "fnmatch": (
        "test.test_fnmatch.FnmatchTestCase.test_fnmatchcase",
        "test.test_fnmatch.FnmatchTestCase.test_char_set",
        "test.test_fnmatch.FnmatchTestCase.test_range",
        "test.test_fnmatch.TranslateTestCase.test_translate",
    ),
    "tomllib": (
        "test.test_tomllib.test_data.TestData.test_valid",
        "test.test_tomllib.test_data.TestData.test_invalid",
        "test.test_tomllib.test_misc.TestMiscellaneous.test_parse_float",
        "test.test_tomllib.test_misc.TestMiscellaneous.test_incorrect_load",
    ),
    "textwrap": (
        "test.test_textwrap.WrapTestCase.test_fix_sentence_endings",
        "test.test_textwrap.WrapTestCase.test_break_on_hyphens",
        "test.test_textwrap.MaxLinesTestCase.test_placeholder",
        "test.test_textwrap.DedentTestCase.test_dedent_uneven",
        "test.test_textwrap.ShortenTestCase.test_simple",
    ),
    "language": (
        "test.test_grammar.TokenTests.test_underscore_literals",
        "test.test_grammar.TokenTests.test_floats",
        "test.test_grammar.GrammarTests.test_try_star",
        "test.test_grammar.GrammarTests.test_matrix_mul",
        "test.test_grammar.GrammarTests.test_comparison",
        "test.test_grammar.GrammarTests.test_lambdef",
        "test.test_grammar.GrammarTests.test_listcomps",
        "test.test_patma.TestPatma.test_patma_009",
        "test.test_patma.TestPatma.test_patma_029",
        "test.test_patma.TestInheritance.test_multiple_inheritance_mapping",
        "test.test_patma.TestTypeErrors.test_match_args_must_be_a_tuple_0",
        "test.test_patma.TestValueErrors.test_mapping_pattern_checks_duplicate_key_1",
        "test.test_except_star.TestExceptStarSplitSemantics.test_multiple_matches_named",
        "test.test_except_star.TestExceptStarReraise.test_reraise_partial_handle_some_named",
        "test.test_except_star.TestExceptStarRaiseFrom.test_raise_handle_all_raise_two_named",
        "test.test_exception_group.ExceptionGroupSplitTests.test_basics_split_by_predicate__match",
        "test.test_exception_group.NestedExceptionGroupSplitTest.test_split_by_type",
        "test.test_exceptions.ExceptionTests.test_context_of_exception_in_try_and_finally",
        "test.test_exceptions.ExceptionTests.testChainingAttrs",
        "test.test_exceptions.AttributeErrorTests.test_getattr_has_name_and_obj",
        "test.test_exceptions.ExceptionTests.test_exception_cleanup_names",
        "test.test_with.ExceptionalTestCase.testMultipleResourcesInSingleStatement",
        "test.test_with.ExitSwallowsExceptionTestCase.testExitTrueSwallowsException",
        "test.test_with.NestedWith.testExceptionInExit",
        "test.test_scope.ScopeTests.testNonLocalClass",
        "test.test_scope.ScopeTests.testClassNamespaceOverridesClosure",
        "test.test_scope.ScopeTests.testUnboundLocal_AfterDel",
        "test.test_generators.ExceptionTest.test_except_throw_exception_context",
        "test.test_generators.GeneratorThrowTest.test_exception_context_with_yield_from",
        "test.test_coroutines.CoroutineTest.test_await_14",
        "test.test_coroutines.CoroutineTest.test_comp_3",
        "test.test_keywordonlyarg.KeywordOnlyArgTestCase.test_default_evaluation_order",
        "test.test_super.TestSuper.test___class___mro",
        "test.test_super.TestSuper.test___classcell___expected_behaviour",
        "test.test_class.ClassTests.testBinaryOps",
        "test.test_descr.ClassPropertiesAndMethods.test_altmro",
        "test.test_descr.ClassPropertiesAndMethods.test_binary_operator_override",
        "test.test_fstring.TestCase.test_format_specifier_expressions",
        "test.test_fstring.TestCase.test_conversions",
        "test.test_named_expressions.NamedExpressionAssignmentTest.test_named_expression_assignment_06",
        "test.test_named_expressions.NamedExpressionScopeTest.test_named_expression_global_scope",
        "test.test_named_expressions.NamedExpressionScopeTest.test_named_expression_nonlocal_scope",
        "test.test_named_expressions.NamedExpressionInvalidTest.test_named_expression_invalid_01",
        "test.test_positional_only_arg.PositionalOnlyTestCase.test_invalid_syntax_errors",
        "test.test_positional_only_arg.PositionalOnlyTestCase.test_optional_positional_only_args",
        "test.test_positional_only_arg.PositionalOnlyTestCase.test_closures",
        "test.test_positional_only_arg.PositionalOnlyTestCase.test_mangling",
        "test.test_decorators.TestDecorators.test_eval_order",
        "test.test_decorators.TestDecorators.test_argforms",
        "test.test_decorators.TestClassDecorators.test_order",
        "test.test_augassign.AugAssignTest.testCustomMethods2",
        "test.test_augassign.AugAssignTest.testSequences",
        "test.test_dictcomps.DictComprehensionTest.test_evaluation_order",
        "test.test_dictcomps.DictComprehensionTest.test_scope_isolation",
        "test.test_string_literals.TestLiterals.test_eval_str_normal",
        "test.test_string_literals.TestLiterals.test_eval_bytes_normal",
        "test.test_string_literals.TestLiterals.test_eval_str_raw",
        "test.test_string_literals.TestLiterals.test_eval_bytes_raw",
        "test.test_opcodes.OpcodeTest.test_raise_class_exceptions",
        "test.test_opcodes.OpcodeTest.test_try_inside_for_loop",
        "test.test_raise.TestRaise.test_except_reraise",
        "test.test_raise.TestRaise.test_nested_reraise",
        "test.test_raise.TestCause.testCauseSyntax",
        "test.test_raise.TestContext.test_context_manager",
        "test.test_raise.TestContext.test_3118",
        "test.test_exception_variations.ExceptTestCases.test_nested_exception_in_finally_with_exception",
        "test.test_exception_variations.ExceptStarTestCases.test_nested_mixed1",
        "test.test_baseexception.ExceptionClassTests.test_inheritance",
        "test.test_baseexception.UsageTests.test_catch_non_BaseException",
        "test.test_compare.ComparisonSimpleTest.test_ne_high_priority",
        "test.test_compare.ComparisonSimpleTest.test_ne_low_priority",
        "test.test_compare.ComparisonFullTest.test_numbers",
        "test.test_richcmp.MiscTest.test_misbehavin",
        "test.test_binop.OperationOrderTests.test_comparison_orders",
        "test.test_binop.FallbackBlockingTests.test_fallback_rmethod_blocking",
        "test.test_unary.UnaryOpTestCase.test_negation_of_exponentiation",
        "test.test_isinstance.TestIsInstanceIsSubclass.test_isinstance_with_or_union",
        "test.test_contains.TestContains.test_block_fallback",
        "test.test_asyncgen.AsyncGenTest.test_async_gen_api_01",
        "test.test_asyncgen.AsyncGenTest.test_async_gen_exception_07",
        "test.test_asyncgen.AsyncGenSyntaxTest.test_async_gen_syntax_01",
    ),
    "builtins": (
        "test.test_builtin.BuiltinTest.test_abs",
        "test.test_builtin.BuiltinTest.test_chr",
        "test.test_builtin.TestSorted.test_basic",
        "test.test_builtin.TestType.test_new_type",
        "test.test_float.HexFloatTestCase.test_from_hex",
        "test.test_float.RoundTestCase.test_format_specials",
        "test.test_float.InfNanTest.test_inf_from_str",
        "test.test_float.GeneralFloatCases.test_floatasratio",
        "test.test_strtod.StrtodTests.test_halfway_cases",
        "test.test_strtod.StrtodTests.test_boundaries",
        "test.test_long.LongTest.test_bit_count",
        "test.test_long.LongTest.test_from_bytes",
        "test.test_long.LongTest.test_division",
        "test.test_long.LongTest.test__format__",
        "test.test_complex.ComplexTest.test_pow",
        "test.test_complex.ComplexTest.test_format",
        "test.test_format.FormatTest.test_common_format",
        "test.test_format.FormatTest.test_negative_zero",
        "test.test_set.TestSet.test_rich_compare",
        "test.test_set.TestFrozenSet.test_hash_effectiveness",
        "test.test_set.TestIdentities.test_binopsVsSubsets",
        "test.test_dict.DictTest.test_dictview_set_operations_on_items",
        "test.test_sort.TestDecorateSortUndecorate.test_reverse_stability",
        "test.test_sort.TestBase.testStressfully",
        "test.test_int.IntTestCases.test_basic",
        "test.test_int.IntTestCases.test_intconversion",
        "test.test_int.IntTestCases.test_int_base_limits",
        "test.test_int.IntStrDigitLimitsTests.test_max_str_digits",
        "test.test_bool.BoolTest.test_math",
        "test.test_bool.BoolTest.test_convert_to_bool",
        "test.test_bool.BoolTest.test_format",
        "test.test_pow.PowTest.test_negative_exponent",
        "test.test_index.BaseTestCase.test_index_returns_int_subclass",
        "test.test_range.RangeTest.test_large_range",
        "test.test_range.RangeTest.test_index",
        "test.test_range.RangeTest.test_contains",
        "test.test_range.RangeTest.test_comparison",
        "test.test_slice.SliceTest.test_indices",
        "test.test_slice.SliceTest.test_cmp",
        "test.test_list.ListTest.test_keywords_in_subclass",
        "test.test_tuple.TupleTest.test_constructors",
        "test.test_enumerate.EnumerateTestCase.test_basicfunction",
        "test.test_enumerate.TestReversed.test_simple",
        "test.test_iter.TestCase.test_builtin_zip",
        "test.test_iter.TestCase.test_builtin_filter",
        "test.test_iter.TestCase.test_in_and_not_in",
        "test.test_property.PropertyTests.test_property_decorator_subclass",
        "test.test_property.PropertyTests.test_property___isabstractmethod__descriptor",
        "test.test_memoryview.OtherTest.test_memoryview_hex",
        "test.test_numeric_tower.HashTest.test_integers",
        "test.test_numeric_tower.HashTest.test_binary_floats",
        "test.test_numeric_tower.ComparisonTest.test_mixed_comparisons",
        "test.test_float.GeneralFloatCases.test_float",
        "test.test_float.GeneralFloatCases.test_is_integer",
        "test.test_float.FormatTestCase.test_issue35560",
        "test.test_complex.ComplexTest.test_truediv",
        "test.test_complex.ComplexTest.test_richcompare_boundaries",
        "test.test_complex.ComplexTest.test_pow_with_small_integer_exponents",
        "test.test_set.TestSet.test_new_or_init",
        "test.test_set.TestFrozenSetSubclass.test_cyclical_repr",
        "test.test_set.TestBasicOpsMixedStringBytes.test_copy",
        "test.test_dict.DictTest.test_invalid_keyword_arguments",
        "test.test_dict.DictTest.test_errors_in_view_containment_check",
        "test.test_dict.DictTest.test_instance_dict_getattr_str_subclass",
        "test.test_memoryview.BytesMemoryviewTest.test_getitem",
        "test.test_memoryview.ArrayMemoryviewTest.test_release",
        "test.test_memoryview.BytesMemorySliceTest.test_issue22668",
        "test.test_enumerate.SubclassTestCase.test_kwargs",
        "test.test_enumerate.TestBig.test_exception_propagation",
        "test.test_enumerate.EnumerateStartTestCase.test_kwargs",
        "test.test_iter.TestCase.test_iter_basic",
        "test.test_iter.TestCase.test_reduce_mutating_builtins_iter",
        "test.test_iter.TestCase.test_iter_range",
        "test.test_index.BaseTestCase.test_basic",
        "test.test_index.ListTestCase.test_setdelitem",
        "test.test_index.ByteArrayTestCase.test_wrappers",
        "test.test_richcmp.VectorTest.test_mixed",
        "test.test_richcmp.NumberTest.test_values",
        "test.test_richcmp.MiscTest.test_exception_message",
        "test.test_dictviews.DictSetTest.test_constructors_not_callable",
        "test.test_dictviews.DictSetTest.test_dict_mixed_keys_items",
        "test.test_dictviews.DictSetTest.test_keys_set_operations",
        "test.test_pow.PowTest.test_powint",
        "test.test_pow.PowTest.test_powfloat",
        "test.test_pow.PowTest.test_other",
        "test.test_unary.UnaryOpTestCase.test_negative",
        "test.test_unary.UnaryOpTestCase.test_positive",
        "test.test_unary.UnaryOpTestCase.test_invert",
        "test.test_property.PropertyTests.test_property_decorator_baseclass",
        "test.test_property.PropertyTests.test_property_set_name_incorrect_args",
        "test.test_property.PropertyUnreachableAttributeWithName.test_get_property",
        "test.test_strtod.StrtodTests.test_short_halfway_cases",
        "test.test_strtod.StrtodTests.test_underflow_boundary",
        "test.test_strtod.StrtodTests.test_bigcomp",
        "test.test_contains.TestContains.test_common_tests",
        "test.test_contains.TestContains.test_builtin_sequence_types",
        "test.test_contains.TestContains.test_nonreflexive",
        "test.test_long.LongTest.test_karatsuba",
        "test.test_long.LongTest.test_mixed_compares",
        "test.test_long.LongTest.test_huge_rshift",
    ),
    "enum": (
        "test.test_enum.TestSpecial.test_custom_strenum",
        "test.test_enum.TestSpecial.test_comparisons",
        "test.test_enum.OldTestFlag.test_boundary",
        "test.test_enum.OldTestIntFlag.test_invert",
        "test.test_enum.TestUnique.test_unique_dirty",
    ),
    "functools": (
        "test.test_functools.TestPartialPy.test_kw_combinations",
        "test.test_functools.TestLRUPy.test_lru",
        "test.test_functools.TestTotalOrdering.test_total_ordering_lt",
        "test.test_functools.TestSingleDispatch.test_compose_mro",
        "test.test_functools.TestCachedProperty.test_cached",
        "test.test_functools.TestCmpToKeyPy.test_cmp_to_key",
    ),
    "operator": (
        "test.test_operator.PyOperatorTestCase.test_attrgetter",
        "test.test_operator.PyOperatorTestCase.test_countOf",
        "test.test_operator.PyOperatorTestCase.test_eq",
    ),
    "dataclasses": (
        "test.test_dataclasses.TestHash.test_hash_rules",
        "test.test_dataclasses.TestFrozen.test_inherit",
        "test.test_dataclasses.TestReplace.test_initvar_with_default_value",
        "test.test_dataclasses.TestMakeDataclass.test_keyword_field_names",
        "test.test_dataclasses.TestDescriptors.test_set_name",
    ),
    "contextlib": (
        "test.test_contextlib.TestExitStack.test_exit_exception_chaining",
        "test.test_contextlib.TestExitStack.test_callback",
        "test.test_contextlib.TestSuppress.test_exception_hierarchy",
        "test.test_contextlib.ContextManagerTestCase.test_contextmanager_except_pep479",
    ),
    "ipaddress": (
        "test.test_ipaddress.IpaddrUnitTest.testCollapsing",
        "test.test_ipaddress.IpaddrUnitTest.testAddrExclude",
        "test.test_ipaddress.ComparisonTests.test_mixed_type_ordering",
        "test.test_ipaddress.AddressTestCase_v6.test_bad_address_split_v6_repeated_double_colon",
    ),
    "uuid": (
        "test.test_uuid.TestUUIDWithoutExtModule.test_UUID",
        "test.test_uuid.TestUUIDWithoutExtModule.test_uuid3",
        "test.test_uuid.TestUUIDWithoutExtModule.test_uuid5",
    ),
    "array": (
        "test.test_array.DoubleTest.test_byteswap",
        "test.test_array.IntTest.test_overflow",
        "test.test_array.UnicodeTest.test_unicode",
    ),
    "unicodedata": (
        "test.test_unicodedata.UnicodeFunctionsTest.test_category",
        "test.test_unicodedata.UnicodeFunctionsTest.test_east_asian_width",
        "test.test_unicodedata.UnicodeFunctionsTest.test_decomposition",
    ),
    "calendar": (
        "test.test_calendar.MondayTestCase.test_february",
        "test.test_calendar.CalendarTestCase.test_itermonthdays4",
        "test.test_calendar.LeapdaysTestCase.test_several_leapyears_in_range",
    ),
    "hashlib": (
        "test.test_hashlib.HashLibTestCase.test_blake2b_vectors",
        "test.test_hashlib.HashLibTestCase.test_case_sha256_3",
        "test.test_hashlib.HashLibTestCase.test_case_md5_0",
    ),
    "gzip": (
        "test.test_gzip.TestGzip.test_compress_mtime",
        "test.test_gzip.TestGzip.test_decompress_limited",
    ),
    "bz2": (
        "test.test_bz2.BZ2DecompressorTest.testDecompressChunks10",
        "test.test_bz2.CompressDecompressTest.testDecompressMultiStream",
    ),
    "configparser": (
        "test.test_configparser.ConfigParserTestCaseExtendedInterpolation.test_extended_interpolation",
        "test.test_configparser.ConfigParserTestCase.test_interpolation",
        "test.test_configparser.ConfigParserTestCase.test_case_sensitivity",
    ),
    "argparse": (
        "test.test_argparse.TestParentParsers.test_groups_parents",
        "test.test_argparse.TestSetDefaults.test_set_defaults_subparsers",
        "test.test_argparse.TestAddSubparsers.test_dest",
    ),
    "plistlib": (
        "test.test_plistlib.TestBinaryPlistlib.test_cycles",
        "test.test_plistlib.TestPlistlib.test_bytes",
    ),
    "xml.etree": (
        "test.test_xml_etree.ElementFindTest.test_findall",
        "test.test_xml_etree.XMLPullParserTest.test_events",
        "test.test_xml_etree.ElementTreeTest.test_entity",
    ),
    "html": (
        "test.test_html.HtmlTests.test_unescape",
    ),
    "typing": (
        "test.test_typing.GenericTests.test_basics",
        "test.test_typing.UnionTests.test_repr",
        "test.test_typing.ProtocolTests.test_basic_protocol",
        "test.test_typing.LiteralTests.test_flatten",
        "test.test_typing.NamedTupleTests.test_annotation_usage_with_default",
        "test.test_typing.TypedDictTests.test_basics_functional_syntax",
        "test.test_typing.GetUtilitiesTestCase.test_get_args",
        "test.test_typing.ParamSpecTests.test_args_kwargs",
        "test.test_typing.TypeVarTests.test_repr",
        "test.test_typing.FinalDecoratorTests.test_dunder_final",
    ),
    "pprint": (
        "test.test_pprint.QueryTestCase.test_basic_line_wrap",
        "test.test_pprint.QueryTestCase.test_compact_width",
        "test.test_pprint.QueryTestCase.test_counter",
    ),
    "reprlib": (
        "test.test_reprlib.ReprTests.test_container",
        "test.test_reprlib.ReprTests.test_numbers",
        "test.test_reprlib.TestRecursiveRepr.test_recursive_repr",
    ),
    "posixpath": (
        "test.test_posixpath.PosixPathTest.test_normpath",
        "test.test_posixpath.PosixPathTest.test_commonpath",
        "test.test_posixpath.PosixPathTest.test_join",
    ),
    "ntpath": (
        "test.test_ntpath.TestNtpath.test_join",
        "test.test_ntpath.TestNtpath.test_normpath",
        "test.test_ntpath.TestNtpath.test_commonpath",
    ),
    "secrets": (
        "test.test_secrets.Token_Tests.test_token_defaults",
        "test.test_secrets.Compare_Digest_Tests.test_bad_types",
    ),
    "quopri": (
        "test.test_quopri.QuopriTestCase.test_encodestring",
        "test.test_quopri.QuopriTestCase.test_decodestring",
        "test.test_quopri.QuopriTestCase.test_encode_header",
    ),
    "colorsys": (
        "test.test_colorsys.ColorsysTest.test_hls_values",
        "test.test_colorsys.ColorsysTest.test_hsv_values",
        "test.test_colorsys.ColorsysTest.test_yiq_roundtrip",
    ),
    "glob": (
        "test.test_glob.GlobTests.test_glob_literal",
        "test.test_glob.GlobTests.test_escape",
    ),
    "html.parser": (
        "test.test_htmlparser.HTMLParserTestCase.test_bare_ampersands",
        "test.test_htmlparser.AttributesTestCase.test_attr_syntax",
        "test.test_htmlparser.AttributesTestCase.test_attr_entity_replacement",
    ),
    "xml.dom.minidom": (
        "test.test_minidom.MinidomTest.testAddAttr",
        "test.test_minidom.MinidomTest.testAltNewline",
        "test.test_minidom.MinidomTest.testAttrListItemNS",
    ),
    "pickle": (
        "test.test_pickle.PyPicklerTests.test_roundtrip_equality",
        "test.test_pickle.PyPicklerTests.test_recursive_list",
        "test.test_pickle.PyPicklerTests.test_ints",
        "test.test_pickle.PyPicklerTests.test_unicode",
        "test.test_pickle.PyUnpicklerTests.test_load_from_data2",
        "test.test_pickle.CompatPickleTests.test_name_mapping",
    ),
    "copyreg": (
        "test.test_copyreg.CopyRegTestCase.test_extension_registry",
        "test.test_copyreg.CopyRegTestCase.test_slotnames",
    ),
    "keyword": (
        "test.test_keyword.Test_iskeyword.test_all_keywords_fail_to_be_used_as_names",
        "test.test_keyword.Test_iskeyword.test_async_and_await_are_keywords",
    ),
    "gettext": (
        "test.test_gettext.GettextTestCase2.test_some_translations",
    ),
    "tokenize": (
        "test.test_tokenize.TokenizeTest.test_int",
        "test.test_tokenize.TokenizeTest.test_float",
        "test.test_tokenize.TestTokenize.test_exact_type",
        "test.test_tokenize.TestDetectEncoding.test_cookie_first_line_no_bom",
        "test.test_tokenize.UntokenizeTest.test_bad_input_order",
    ),
    "netrc": (
        "test.test_netrc.NetrcTestCase.test_comment_after_machine_line",
    ),
    "stringprep": (
        "test.test_stringprep.StringprepTests.test",
    ),
    "cmath": (
        "test.test_cmath.CMathTests.test_constants",
        "test.test_cmath.CMathTests.test_input_type",
        "test.test_cmath.CMathTests.testAtanSign",
        "test.test_cmath.IsCloseTests.test_complex_values",
    ),
    "wave": (
        "test.test_wave.WaveLowLevelTest.test_read_no_chunks",
        "test.test_wave.WaveLowLevelTest.test_read_wrong_form",
    ),
    "tarfile": (
        "test.test_tarfile.MiscTest.test_number_field_limits",
        "test.test_tarfile.MiscTest.test_read_number_fields",
        "test.test_tarfile.MiscTest.test_write_number_fields",
        "test.test_tarfile.LimitsTest.test_ustar_limits",
        "test.test_tarfile.LimitsTest.test_pax_limits",
        "test.test_tarfile.PaxReadTest.test_pax_number_fields",
    ),
    "lzma": (
        "test.test_lzma.CompressDecompressFunctionTestCase.test_decompress_good_input",
        "test.test_lzma.CompressDecompressFunctionTestCase.test_decompress_multistream",
        "test.test_lzma.MiscellaneousTestCase.test__encode_filter_properties",
        "test.test_lzma.CompressorDecompressorTestCase.test_decompressor_chunks",
    ),
    "getopt": (
        "test.test_getopt.GetoptTests.test_gnu_getopt",
        "test.test_getopt.GetoptTests.test_do_longs",
        "test.test_getopt.GetoptTests.test_getopt",
    ),
    "optparse": (
        "test.test_optparse.TestStandard.test_abbrev_long_option",
        "test.test_optparse.TestParseNumber.test_parse_num_ok",
        "test.test_optparse.TestCallbackVarArgs.test_variable_args",
        "test.test_optparse.TestHelp.test_help_long_opts_first",
    ),
    "xml.sax": (
        "test.test_sax.SaxutilsTest.test_escape_all",
        "test.test_sax.SaxutilsTest.test_quoteattr_basic",
        "test.test_sax.StringXmlgenTest.test_xmlgen_basic",
        "test.test_sax.ExpatReaderTest.test_expat_attrs_wattr",
        "test.test_sax.LexicalHandlerTest.test_handlers",
    ),
    "stat": (
        "test.test_stat.TestFilemodePyStat.test_mode",
        "test.test_stat.TestFilemodePyStat.test_directory",
    ),
    "http.cookies": (
        "test.test_http_cookies.CookieTests.test_basic",
        "test.test_http_cookies.CookieTests.test_load",
        "test.test_http_cookies.MorselTests.test_setter",
        "test.test_http_cookies.MorselTests.test_eq",
    ),
    "urllib.robotparser": (
        "test.test_robotparser.UserAgentWildcardTest.test_good_urls",
        "test.test_robotparser.CrawlDelayAndCustomAgentTest.test_bad_urls",
        "test.test_robotparser.SitemapTest.test_site_maps",
    ),
    "io": (
        "test.test_memoryio.PyBytesIOTest.test_read",
        "test.test_memoryio.PyBytesIOTest.test_readinto",
        "test.test_memoryio.PyBytesIOTest.test_getbuffer",
        "test.test_memoryio.PyStringIOTest.test_newline_none",
        "test.test_memoryio.PyStringIOTest.test_newlines_property",
        "test.test_memoryio.PyStringIOTest.test_lone_surrogates",
    ),
    "marshal": (
        "test.test_marshal.IntTestCase.test_ints",
        "test.test_marshal.ExceptionTestCase.test_exceptions",
        "test.test_marshal.BufferTestCase.test_memoryview",
        "test.test_marshal.BugsTestCase.test_large_marshal",
        "test.test_marshal.InstancingTestCase.testFloat",
        "test.test_marshal.InstancingTestCase.testDict",
    ),
    "queue": (
        "test.test_queue.PyQueueTest.test_queue_task_done",
        "test.test_queue.CQueueTest.test_basic",
        "test.test_queue.PyLifoQueueTest.test_nowait",
        "test.test_queue.PyPriorityQueueTest.test_queue_task_done",
        "test.test_queue.CPriorityQueueTest.test_basic",
        "test.test_queue.PySimpleQueueTest.test_order",
    ),
    "time": (
        "test.test_time.TimeTestCase.test_data_attributes",
        "test.test_time.TimeTestCase.test_epoch",
        "test.test_time.TimeTestCase.test_strptime",
        "test.test_time.TimeTestCase.test_asctime_bounding_check",
        "test.test_time.TimeTestCase.test_localtime_without_arg",
        "test.test_time.TimeTestCase.test_get_clock_info",
        "test.test_strptime.LocaleTime_Tests.test_weekday",
        "test.test_strptime.TimeRETests.test_pattern_escaping",
        "test.test_strptime.StrptimeTests.test_year",
        "test.test_strptime.StrptimeTests.test_second",
        "test.test_strptime.StrptimeTests.test_bad_offset",
        "test.test_strptime.Strptime12AMPMTests.test_twelve_noon_midnight",
    ),
    "timeit": (
        "test.test_timeit.TestTimeit.test_reindent_empty",
        "test.test_timeit.TestTimeit.test_timer_empty_stmt",
        "test.test_timeit.TestTimeit.test_timeit_function_zero_iters",
        "test.test_timeit.TestTimeit.test_repeat_callable_setup",
        "test.test_timeit.TestTimeit.test_main_seconds",
        "test.test_timeit.TestTimeit.test_main_fixed_reps",
    ),
    "weakref": (
        "test.test_weakset.TestWeakSet.test_methods",
        "test.test_weakset.TestWeakSet.test_and",
        "test.test_weakset.TestWeakSet.test_gt",
        "test.test_weakset.TestWeakSet.test_clear",
        "test.test_weakset.TestWeakSet.test_update",
        "test.test_weakset.TestWeakSet.test_isub",
    ),
    "numbers": (
        "test.test_numeric_tower.HashTest.test_bools",
        "test.test_numeric_tower.HashTest.test_complex",
        "test.test_numeric_tower.HashTest.test_decimals",
        "test.test_numeric_tower.HashTest.test_fractions",
        "test.test_numeric_tower.HashTest.test_hash_normalization",
        "test.test_numeric_tower.ComparisonTest.test_complex",
    ),
}


def module_path(module, lib=None):
    """Source file of a dotted module, relative to Lib/. With an extracted Lib directory,
    a package points to its __init__.py."""
    path = module.replace(".", "/")
    if lib and (Path(lib) / path / "__init__.py").is_file():
        return path + "/__init__.py"
    return path + ".py"


def test_location(test_id, lib=None):
    """Split a test id into the source file path, relative to Lib/, and the class and method names."""
    module, cls, method = test_id.rsplit(".", 2)
    return module_path(module, lib), cls, method


def parse_source(lib, path):
    """Classes of a source file, and the names it imports from the test package with their dotted targets."""
    import ast
    import warnings
    try:
        # test_fstring has invalid escape sequences on purpose.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse((Path(lib) / path).read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return {}, {}
    classes = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    imports = {alias.asname or alias.name: f"{node.module}.{alias.name}"
               for node in tree.body if isinstance(node, ast.ImportFrom) and node.level == 0
               and (node.module or "").split(".")[0] == "test" for alias in node.names}
    return classes, imports


def method_source(test_id, lib):
    """File and line of the test method in an extracted Lib directory, following base classes
    defined in the same file or imported from another test module, such as test.pickletester.
    The line is None when the method is not found."""
    import ast
    path, cls, method = test_location(test_id, lib)
    parsed = {}
    pending, seen = [(path, cls)], set()
    while pending:
        current, name = pending.pop(0)
        if (current, name) in seen:
            continue
        seen.add((current, name))
        if current not in parsed:
            parsed[current] = parse_source(lib, current)
        classes, imports = parsed[current]
        if name not in classes:
            if name in imports:
                module, imported = imports[name].rsplit(".", 1)
                pending.append((module_path(module, lib), imported))
            continue
        for item in classes[name].body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == method:
                return current, item.lineno
        for base in classes[name].bases:
            if isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name) and base.value.id in imports:
                pending.append((module_path(imports[base.value.id], lib), base.attr))
            else:
                pending.append((current, base.id if isinstance(base, ast.Name) else getattr(base, "attr", "")))
    return path, None


def source_url(test_id, lib=None, reference=REFERENCES[DEFAULT]):
    """Immutable link to an upstream test: the release tag, and the method line when known."""
    if test_id is None:
        return None
    path, line = method_source(test_id, lib) if lib else (test_location(test_id)[0], None)
    return reference.source_root + path + (f"#L{line}" if line else "")
