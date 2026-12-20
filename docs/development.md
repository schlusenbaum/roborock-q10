# Development

Local tests use Python 3.12, Pillow, synthetic data and Home Assistant stubs. They do not start a cleaning cycle.

```sh
python -B -m unittest discover -s tests -v
python package_local.py
```

The script packages only listed files. Use `dist/roborock-q10-manual.zip` for installation under the configuration directory and `dist/roborock_q10.zip` for HACS. Keep room profiles, maps and diagnostic output private.
