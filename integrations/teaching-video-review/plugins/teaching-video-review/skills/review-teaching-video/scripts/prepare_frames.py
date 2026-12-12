#!/usr/bin/env python3
"""Index native video PTS and prepare review candidates from decoded pixels."""

import argparse
import csv
import gzip
import hashlib
import io
import math
import json
from collections import Counter
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def planes(frame):
    """Use native YUV420 when available, preserving full luma and chroma detail."""
    if frame.format.name not in {'yuv420p', 'yuvj420p'}:
        frame = frame.reformat(format='yuv420p')
    return tuple(np.frombuffer(plane, np.uint8).reshape(plane.height, plane.line_size)
                 [:, :plane.width].copy() for plane in frame.planes)


def screen_planes(current, region, mask):
    result = []
    for i, plane in enumerate(current):
        scale = 1 if i == 0 else 2
        if mask:
            x0, y0, x1, y1 = (coordinate // scale for coordinate in mask)
            plane = plane.copy()
            plane[y0:y1, x0:x1] = 0
        if region:
            x0, y0, x1, y1 = (coordinate // scale for coordinate in region)
            plane = plane[y0:y1, x0:x1]
        result.append(plane)
    return tuple(result)


def metrics(current, previous):
    """Measure overall changed area and local pixel changes across all planes."""
    fraction = 0.0
    tile_top = 0.0
    for left, right in zip(current, previous):
        delta = np.abs(np.subtract(left, right, dtype=np.int16))
        changed = delta >= 16
        area = float(changed.mean())
        fraction = max(fraction, area)
        if area < 0.0007:
            continue
        height, width = changed.shape
        # Fold the edge into a complete tile by padding. Small labels also affect local tiles.
        pad_height, pad_width = (-height % 8), (-width % 8)
        padded = np.pad(changed, ((0, pad_height), (0, pad_width)))
        top = padded.reshape(padded.shape[0] // 8, 8, padded.shape[1] // 8, 8).sum(axis=(1, 3)).max()
        tile_top = max(tile_top, float(top / 64))
    return fraction, tile_top


def selected(score, threshold):
    return score[0] >= threshold or (score[0] >= threshold * 0.38 and score[1] >= 0.72)


def timestamp(millis):
    seconds, remainder = divmod(millis, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f'{hours:02}:{minutes:02}:{seconds:02}.{remainder:03}'


def write_sheets(output, occurrences, folder='sheets', rows=4, panel_width=800, panel_height=405):
    (output / folder).mkdir(exist_ok=True)
    font = ImageFont.load_default(size=20)
    sheets = []
    # Collapse adjacent exact image repeats for display. Other visits keep their place in the sequence.
    runs = []
    for item in occurrences:
        if runs and runs[-1][-1]['path'] == item['path']:
            runs[-1].append(item)
        else:
            runs.append([item])
    panels = rows * 2
    for offset in range(0, len(runs), panels):
        group = runs[offset:offset + panels]
        canvas = Image.new('RGB', (panel_width * 2, ((len(group) + 1) // 2) * panel_height), '#202020')
        draw = ImageDraw.Draw(canvas)
        path = f'{folder}/sheet-{offset // panels + 1:04d}.jpg'
        for position, run in enumerate(group):
            x, y = panel_width * (position % 2), panel_height * (position // 2)
            with Image.open(output / run[0]['path']) as frame:
                frame.thumbnail((panel_width, panel_height - 35), Image.Resampling.LANCZOS)
                canvas.paste(frame, (x, y + 32))
            label = run[0]['timestamp']
            if len(run) > 1:
                label += f" – {run[-1]['timestamp']} ({len(run)} отборов)"
            draw.text((x + 8, y + 5), label, font=font, fill='white')
            for item in run:
                item.update(sheet=path, cell=position + 1)
        canvas.save(output / path, quality=92, subsampling=0)
        sheets.append({'path': path, 'sha256': digest(output / path)})
    return sheets


def build(media, output, start, end, baseline, source_sha, region, mask, threshold, scene_sheets):
    if output.exists() and any(output.iterdir()):
        raise ValueError('Output directory must be empty; preserve earlier evidence')
    for folder in ('frames', 'sheets'):
        (output / folder).mkdir(parents=True, exist_ok=True)
    frame_map = output / 'frame-map.csv.gz'
    occurrences, unique, counts = [], {}, Counter()
    previous = anchor = None
    pixel_digest = None
    next_sample = start
    latest = first_pts = last_pts = None
    with av.open(str(media)) as container, frame_map.open('wb') as compressed:
        stream = container.streams.video[0]
        stream.thread_count = 2
        interval_end = end if end is not None else float(stream.duration * stream.time_base)
        if start:
            container.seek(int(start / stream.time_base), stream=stream, backward=True)
        with gzip.GzipFile(filename='', mode='wb', fileobj=compressed, mtime=0) as zipped:
            with io.TextIOWrapper(zipped, encoding='utf-8', newline='') as destination:
                mapping = csv.writer(destination, lineterminator='\n')
                mapping.writerow(('pts', 'seconds', 'selected_id', 'preceding_candidate_id',
                                  'fraction_previous', 'tile_previous', 'fraction_anchor', 'tile_anchor', 'pixel_exact_repeat'))
                for frame in container.decode(stream):
                    pts = frame.pts
                    if pts is None:
                        raise ValueError('Decoded frame missing PTS')
                    seconds = pts * frame.time_base
                    if seconds < start:
                        continue
                    if seconds >= interval_end:
                        break
                    if last_pts is not None and pts <= last_pts:
                        raise ValueError(f'Nonmonotonic PTS {last_pts} -> {pts}')
                    if first_pts is None:
                        first_pts = pts
                    last_pts = pts
                    counts['decoded'] += 1
                    original = planes(frame)
                    hasher = hashlib.blake2b(digest_size=16)
                    for plane in original:
                        hasher.update(plane)
                    current = screen_planes(original, region, mask)
                    current_digest = hasher.digest()
                    repeat = current_digest == pixel_digest
                    direct = metrics(current, previous) if previous is not None and not repeat else (0.0, 0.0)
                    if repeat:
                        counts['exact_consecutive_repeats'] += 1
                    if anchor is None or anchor is previous:
                        accumulated = direct
                    elif repeat:
                        accumulated = last_accumulated
                    else:
                        accumulated = metrics(current, anchor)
                    flags = []
                    nominal = None
                    if seconds >= next_sample:
                        nominal = next_sample
                        next_sample += baseline
                        while seconds >= next_sample:
                            next_sample += baseline
                        flags.append('baseline')
                    if previous is None:
                        flags.append('interval-start')
                    elif selected(direct, threshold):
                        flags.append('immediate-change')
                    if anchor is not None and selected(accumulated, threshold):
                        flags.append('change-from-anchor')
                    if flags:
                        asset = unique.get(current_digest)
                        if asset is None:
                            millis = round(seconds * 1000)
                            path = f'frames/frame-{millis:09d}.jpg'
                            frame.to_image().save(output / path, quality=96, subsampling=0)
                            asset = {'path': path, 'sha256': digest(output / path)}
                            unique[current_digest] = asset
                        item = dict(asset, id=len(occurrences) + 1, pts=pts, seconds=float(seconds),
                                    timestamp=timestamp(round(seconds * 1000)), reasons=flags,
                                    nominal_seconds=nominal)
                        occurrences.append(item)
                        latest = item['id']
                        counts.update(flags)
                        anchor = current
                        last_accumulated = (0.0, 0.0)
                    else:
                        last_accumulated = accumulated
                    mapping.writerow((pts, f'{float(seconds):.6f}', latest if flags else '', latest,
                                      *(f'{score:.6f}' for score in (*direct, *accumulated)), int(repeat)))
                    previous = current
                    pixel_digest = current_digest
        compressed.flush()
        if not occurrences:
            raise ValueError('No frames decoded in requested interval')
        report = {
            'status': 'prepared-not-viewed', 'source': media.parent.name + '/' + media.name,
            'source_sha256': source_sha, 'video_dimensions': [stream.width, stream.height],
            'time_base': str(stream.time_base), 'video_frames_declared': stream.frames,
            'video_duration_seconds': float(stream.duration * stream.time_base),
            'interval_seconds': [start, interval_end], 'baseline_seconds': baseline,
            'first_pts': first_pts, 'last_pts': last_pts,
            'counts': dict(counts, occurrences=len(occurrences), assets=len(unique)),
            'frame_map': {'path': 'frame-map.csv.gz', 'sha256': digest(frame_map)},
            'change_detection': {'region_xyxy': region, 'mask_xyxy': mask,
                                 'changed_area_threshold': threshold, 'changes_only_in_sheets': scene_sheets},
            'sheets': write_sheets(output, [item for item in occurrences if not scene_sheets or
                                           item['reasons'] != ['baseline']]),
            'occurrences': occurrences,
        }
    (output / 'index.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(output, report['counts'], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('media', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--start', type=int, default=0)
    parser.add_argument('--end', type=int)
    parser.add_argument('--baseline', type=int, default=2)
    parser.add_argument('--region', type=int, nargs=4, metavar=('X0', 'Y0', 'X1', 'Y1'))
    parser.add_argument('--mask', type=int, nargs=4, metavar=('X0', 'Y0', 'X1', 'Y1'))
    parser.add_argument('--threshold', type=float, default=0.009)
    parser.add_argument('--scene-sheets', action='store_true', help='Exclude baseline-only samples from sheets')
    args = parser.parse_args()
    if args.start < 0 or args.baseline <= 0 or (args.end is not None and args.end <= args.start):
        parser.error('Invalid interval or baseline')
    if not math.isfinite(args.threshold) or not 0 < args.threshold <= 1:
        parser.error('Threshold must be finite and in (0, 1]')
    with av.open(str(args.media)) as container:
        stream = container.streams.video[0]
        duration = float(stream.duration * stream.time_base) if stream.duration else None
        if duration is not None and (args.start >= duration or (args.end is not None and args.end > math.ceil(duration))):
            parser.error('Requested interval exceeds source duration')
        for box in (args.region, args.mask):
            if box and not (0 <= box[0] < box[2] <= stream.width and 0 <= box[1] < box[3] <= stream.height):
                parser.error('ROI or mask outside source dimensions')
    build(args.media, args.output, args.start, args.end, args.baseline, digest(args.media),
          args.region, args.mask, args.threshold, args.scene_sheets)


if __name__ == '__main__':
    main()
