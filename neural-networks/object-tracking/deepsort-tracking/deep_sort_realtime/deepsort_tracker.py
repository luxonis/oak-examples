import logging
from typing import List, Tuple

import cv2
import depthai as dai
import numpy as np

from deep_sort_realtime.deep_sort import nn_matching
from deep_sort_realtime.deep_sort.detection import Detection
from deep_sort_realtime.deep_sort.tracker import Tracker
from deep_sort_realtime.utils.nms import non_max_suppression

logger = logging.getLogger(__name__)


class DeepSort(object):
    def __init__(
        self,
        max_age=30,
        nms_max_overlap=1.0,
        max_cosine_distance=0.2,
        nn_budget=None,
        override_track_class=None,
        embedder=None,
        half=True,
        bgr=True,
        embedder_gpu=True,
        embedder_wts=None,
        polygon=False,
        today=None,
    ):
        """

        Parameters
        ----------
        max_age : Optional[int] = 30
            Maximum number of missed misses before a track is deleted.
        nms_max_overlap : Optional[float] = 1.0
            Non-maxima suppression threshold: Maximum detection overlap, if is 1.0, nms will be disabled
        max_cosine_distance : Optional[float] = 0.2
            Gating threshold for cosine distance
        nn_budget :  Optional[int] = None
            Maximum size of the appearance descriptors, if None, no budget is enforced
        override_track_class : Optional[object] = None
            Giving this will override default Track class, this must inherit Track
        embedder : None
            Embeddings come from the OAK ReID network; host embedders are not supported.
        half : Optional[bool] = True
            Unused; precision is configured on the OAK ReID network.
        bgr : Optional[bool] = True
            Unused; input format is configured on the OAK ReID network.
        embedder_gpu: Optional[bool] = True
            Unused; embeddings are computed by the OAK ReID network.
        embedder_wts: Optional[str] = None
            Unused; model weights are configured on the OAK ReID network.
        polygon: Optional[bool] = False
            Whether detections are polygons (e.g. oriented bounding boxes)
        today: Optional[datetime.date]
            Provide today's date, for naming of tracks
        """
        self.nms_max_overlap = nms_max_overlap
        metric = nn_matching.NearestNeighborDistanceMetric(
            "cosine", max_cosine_distance, nn_budget
        )
        self.tracker = Tracker(
            metric,
            max_age=max_age,
            # override_track_class=override_track_class,
            today=today,
        )

        if embedder is not None:
            raise ValueError(
                "This OAK example requires embeddings from its ReID network"
            )
        self.polygon = polygon
        logger.info("DeepSort Tracker initialised")
        logger.info(f"- max age: {max_age}")
        logger.info(f"- appearance threshold: {max_cosine_distance}")
        logger.info(
            f"- nms threshold: {'OFF' if self.nms_max_overlap == 1.0 else self.nms_max_overlap}"
        )
        logger.info(f"- max num of appearance features: {nn_budget}")
        logger.info(
            f"- overriding track class : {'No' if override_track_class is None else 'Yes'}"
        )
        logger.info(f"- today given : {'No' if today is None else 'Yes'}")
        logger.info(f"- polygon detections : {'No' if polygon is False else 'Yes'}")

    def iter(
        self,
        detections: List[dai.ImgDetection],
        embeddings: List[dai.NNData],
        resolution: Tuple[int, int],
    ):
        width, height = resolution
        # Decode detections into bounding boxes
        object_bbs = self.decode_dets(detections, (width, height))
        # Calculate embeddings for each crop
        object_embeds = np.array(
            [
                np.asarray(emb.getFirstTensor(dequantize=True)).flatten()
                for emb in embeddings
            ]
        )
        # Track iteration
        object_tracks = self.update_tracks(object_bbs, embeds=object_embeds)
        return object_tracks

    def decode_dets(self, detections, shape):
        bbs = []
        W, H = shape
        for detection in detections:
            x1, y1, x2, y2 = (
                int(detection.xmin * W),
                int(detection.ymin * H),
                int(detection.xmax * W),
                int(detection.ymax * H),
            )
            w, h = x2 - x1, y2 - y1
            bbs.append(
                (
                    [x1, y1, w, h],
                    detection.confidence,
                    detection.label,
                    [x1 / W, y1 / H],
                )
            )
        return bbs

    def update_tracks(self, raw_detections, embeds=None, frame=None, today=None):
        """Run multi-target tracker on a particular sequence.

        Parameters
        ----------
        raw_detections (horizontal bb) : List[ Tuple[ List[float or int], float, str ] ]
            List of detections, each in tuples of ( [left,top,w,h] , confidence, detection_class)
        raw_detections (polygon) : List[ List[float], List[int or str], List[float] ]
            List of Polygons, Classes, Confidences. All 3 sublists of the same length. A polygon defined as a ndarray-like [x1,y1,x2,y2,...].
        embeds : Optional[ List[] ] = None
            List of appearance features corresponding to detections
        frame : Optional [ np.ndarray ] = None
            Unused; appearance features must be supplied in embeds.
        today: Optional[datetime.date]
            Provide today's date, for naming of tracks

        Returns
        -------
        list of track objects (Look into track.py for more info or see "main" section below in this script to see simple example)

        """

        if embeds is None:
            raise ValueError("Embeddings from the ReID network must be provided")

        if not self.polygon:
            # raw_detections = [d for d in raw_detections if d[0][2] > 0 and d[0][3] > 0]

            # Proper deep sort detection objects that consist of bbox, confidence and embedding.
            detections = self.create_detections(raw_detections, embeds)
        else:
            polygons, bounding_rects = self.process_polygons(raw_detections[0])

            # Proper deep sort detection objects that consist of bbox, confidence and embedding.
            detections = self.create_detections_poly(
                raw_detections, embeds, bounding_rects
            )

        # Run non-maxima suppression.
        boxes = np.array([d.ltwh for d in detections])
        scores = np.array([d.confidence for d in detections])
        # if self.nms_max_overlap < 1.0:
        # nms_tic = time.perf_counter()
        indices = non_max_suppression(boxes, self.nms_max_overlap, scores)
        # nms_toc = time.perf_counter()
        # logger.debug(f'nms time: {nms_toc-nms_tic}s')
        detections = [detections[i] for i in indices]

        # Update tracker.
        self.tracker.predict()
        self.tracker.update(detections)  # , today=today)

        return self.tracker.tracks

    def refresh_track_ids(self):
        self.tracker._next_id

    def create_detections(self, raw_dets, embeds):
        detection_list = []
        for i, (raw_det, embed) in enumerate(zip(raw_dets, embeds)):
            detection_list.append(
                Detection(raw_det[0], raw_det[1], embed, class_name=raw_det[2], id=i)
            )
        return detection_list

    def create_detections_poly(self, dets, embeds, bounding_rects):
        detection_list = []
        dets.extend([embeds, bounding_rects])
        for raw_polygon, cl, score, embed, bounding_rect in zip(*dets):
            x, y, w, h = bounding_rect
            x = max(0, x)
            y = max(0, y)
            bbox = [x, y, w, h]
            detection_list.append(
                Detection(bbox, score, embed, class_name=cl, others=raw_polygon)
            )
        return detection_list

    @staticmethod
    def process_polygons(raw_polygons):
        polygons = [
            [polygon[x : x + 2] for x in range(0, len(polygon), 2)]
            for polygon in raw_polygons
        ]
        bounding_rects = [
            cv2.boundingRect(np.array([polygon]).astype(int)) for polygon in polygons
        ]
        return polygons, bounding_rects

    @staticmethod
    def crop_bb(frame, raw_dets):
        crops = []
        im_height, im_width = frame.shape[:2]
        for detection in raw_dets:
            l, t, w, h = [int(x) for x in detection[0]]
            r = l + w
            b = t + h
            crop_l = max(0, l)
            crop_r = min(im_width, r)
            crop_t = max(0, t)
            crop_b = min(im_height, b)
            crops.append(frame[crop_t:crop_b, crop_l:crop_r])
        return crops

    @staticmethod
    def crop_poly_pad_black(frame, polygons, bounding_rects):
        masked_polys = []
        im_height, im_width = frame.shape[:2]
        for polygon, bounding_rect in zip(polygons, bounding_rects):
            mask = np.zeros(frame.shape, dtype=np.uint8)
            polygon_mask = np.array([polygon]).astype(int)
            cv2.fillPoly(mask, polygon_mask, color=(255, 255, 255))

            # apply the mask
            masked_image = cv2.bitwise_and(frame, mask)

            # crop masked image
            x, y, w, h = bounding_rect
            crop_l = max(0, x)
            crop_r = min(im_width, x + w)
            crop_t = max(0, y)
            crop_b = min(im_height, y + h)
            cropped = masked_image[crop_t:crop_b, crop_l:crop_r].copy()
            masked_polys.append(np.array(cropped))
        return masked_polys

    def delete_all_tracks(self):
        self.tracker.delete_all_tracks()
