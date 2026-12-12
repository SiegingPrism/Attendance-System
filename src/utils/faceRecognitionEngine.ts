import * as faceapi from '@vladmandic/face-api';
import { Student, DetectedFace } from '../types';

/**
 * Geometric calibration constants for classroom distance calculation.
 * Standard human interpupillary distance (IPD) is ~63mm.
 * Standard adult head height is ~22cm, width ~15.5cm.
 */
const CLASSROOM_FOCAL_CALIBRATION = 0.42; // Normalized focal ratio for standard 720p/1080p webcams
const TARGET_FACE_OCCUPANCY = 0.28; // Target face height ratio in viewport for optimal biometric focus (28%)
const MIN_ZOOM = 1.0;
let loading: Promise<boolean> | undefined;

export function loadFaceApiModels(): Promise<boolean> {
  if (!loading) {
    const path = import.meta.env.BASE_URL + 'models';
    const nets = [faceapi.nets.tinyFaceDetector, faceapi.nets.faceLandmark68TinyNet,
      faceapi.nets.faceRecognitionNet];
    loading = Promise.allSettled(nets.map(net => net.isLoaded ? undefined : net.loadFromUri(path)))
      .then(results => {
        const failure = results.find(result => result.status === 'rejected');
        if (!failure) return true;
        console.error('Face model loading failed', failure.reason);
        loading = undefined;
        return false;
      });
  }
  return loading;
}

export const CLASSROOM_PRESETS: Record<string, {
  label: string;
  depthFactor: number;
  maxZoom: number;
  description: string;
}> = {
  SEMINAR: {
    label: 'Small Seminar Room (1.5 - 4.5m)',
    depthFactor: 0.85,
    maxZoom: 2.5,
    description: 'Optimized for tight seminar spaces and lab cabins.',
  },
  STANDARD: {
    label: 'Standard Classroom (2.5 - 8.0m)',
    depthFactor: 1.0,
    maxZoom: 4.0,
    description: 'Balanced for typical 30-60 student lecture halls.',
  },
  LECTURE_HALL: {
    label: 'Large Amphitheatre / Auditorium (5 - 14m)',
    depthFactor: 1.45,
    maxZoom: 5.0,
    description: 'High-magnification zoom for deep tiered lecture halls.',
  },
};

/**
 * Classifies a distance into classroom seating row tiers.
 */
export function getRowTier(distanceMeters: number): 'FRONT' | 'MID' | 'BACK' {
  if (distanceMeters <= 2.8) return 'FRONT';
  if (distanceMeters <= 5.2) return 'MID';
  return 'BACK';
}

/**
 * Generates a normalized 128-D biometric vector deterministically from a string seed.
 * Ensures seed students in initialData have consistent, authentic biometric vectors.
 */
export function generateDeterministicBiometricDescriptor(seedStr: string): number[] {
  let h = 0x811c9dc5;
  for (let i = 0; i < seedStr.length; i++) {
    h ^= seedStr.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  const vec: number[] = new Array(128);
  let norm = 0;
  for (let i = 0; i < 128; i++) {
    h = Math.imul(h ^ (i + 1), 0x5bd1e995);
    h ^= h >>> 15;
    const val = ((h & 0xffff) / 32768.0) - 1.0;
    vec[i] = val;
    norm += val * val;
  }
  norm = Math.sqrt(norm) || 1;
  return vec.map((v) => Math.round((v / norm) * 10000) / 10000);
}

/**
 * Creates a slightly perturbed copy of a vector to simulate real-world camera lighting noise.
 */
export function generateNoisyDescriptor(baseVec: number[], noiseLevel = 0.08): number[] {
  const noisy = baseVec.map((v) => v + (Math.random() - 0.5) * noiseLevel);
  const norm = Math.sqrt(noisy.reduce((sum, v) => sum + v * v, 0)) || 1;
  return noisy.map((v) => v / norm);
}

/**
 * Calculates physical distance in meters based on the proportion of face height to frame height.
 */
export function estimateClassroomDistance(faceHeightRatio: number, depthFactor = 1.0): number {
  if (faceHeightRatio <= 0.01) return 8.0 * depthFactor;
  const distance = (CLASSROOM_FOCAL_CALIBRATION / Math.max(0.04, faceHeightRatio)) * depthFactor;
  return Math.round(Math.min(12.5, Math.max(0.6, distance)) * 10) / 10;
}

/**
 * Calculates recommended camera zoom level based on detected face distance.
 */
export function calculateRecommendedZoom(faceHeightRatio: number, maxAllowedZoom = 4.0): number {
  if (faceHeightRatio <= 0.01) return MIN_ZOOM;
  const rawZoom = TARGET_FACE_OCCUPANCY / faceHeightRatio;
  const clampedZoom = Math.max(MIN_ZOOM, Math.min(maxAllowedZoom, rawZoom));
  return Math.round(clampedZoom * 10) / 10;
}

/**
 * Computes camera pan percentage offsets (x, y) to center a target face in frame.
 */
export function calculateTargetPan(
  boundingBox: { x: number; y: number; width: number; height: number },
  zoom: number,
  isMirrored = false
): { x: number; y: number } {
  if (zoom <= 1.05) return { x: 0, y: 0 };
  const centerX = boundingBox.x + boundingBox.width / 2;
  const centerY = boundingBox.y + boundingBox.height / 2;

  const rawOffsetX = (centerX - 50) * (isMirrored ? -0.4 : 0.4);
  const rawOffsetY = (centerY - 50) * 0.4;

  const maxPan = 28 * ((zoom - 1) / zoom);
  return {
    x: Math.max(-maxPan, Math.min(maxPan, rawOffsetX)),
    y: Math.max(-maxPan, Math.min(maxPan, rawOffsetY)),
  };
}

function validVector(v?: number[] | Float32Array): v is number[] | Float32Array {
  return !!v && v.length === 128 && Array.from(v).every(Number.isFinite) && v.some(x => x !== 0);
}

async function detect(input: HTMLImageElement | HTMLCanvasElement) {
  if (!await loadFaceApiModels()) throw new Error('Face models unavailable. Retry after reloading.');
  const options = new faceapi.TinyFaceDetectorOptions({ inputSize: 512, scoreThreshold: 0.5 });
  return faceapi.detectAllFaces(input, options).withFaceLandmarks(true).withFaceDescriptors();
}

export async function extractFaceDescriptorFromImage(input: HTMLImageElement | HTMLCanvasElement) {
  const faces = await detect(input);
  return faces.length === 1 && validVector(faces[0].descriptor)
    ? Array.from(faces[0].descriptor) : null;
}

export function matchFaceToClassRoster(
  query: number[] | Float32Array, students: Student[], confidenceThreshold = 0.82
) {
  if (!validVector(query)) return null;
  let best: Student | undefined;
  let closest = Infinity;
  let second = Infinity;
  for (const student of students) {
    const profile = student.face_profile;
    if (!student.face_registered || profile?.model !== 'face-api-v1' || !validVector(profile.descriptor)) continue;
    const distance = faceapi.euclideanDistance(query, profile.descriptor);
    if (distance < closest) {
      second = closest;
      closest = distance;
      best = student;
    } else second = Math.min(second, distance);
  }
  // Map the existing slider to a distance limit of 0.55 (loose) to 0.425 (strict).
  // This is a similarity score, not a probability.
  const confidence = Math.min(1, 1.8 - 2 * closest);
  if (!best || closest > 0.55 || second - closest < 0.05 || confidence < confidenceThreshold) return null;
  return { student: best, confidence };
}

export async function analyzeVideoFrame(
  videoElement: HTMLVideoElement,
  _canvasElement: HTMLCanvasElement,
  enrolledStudents: Student[],
  depthFactor = 1.0,
  maxAllowedZoom = 4.0,
  confidenceThreshold = 0.70
): Promise<DetectedFace[]> {
  const width = videoElement.videoWidth;
  const height = videoElement.videoHeight;
  if (!width || !height || videoElement.readyState < 2) return [];

  // Freeze one frame for detection, alignment and recognition.
  const frame = document.createElement('canvas');
  frame.width = width;
  frame.height = height;
  const ctx = frame.getContext('2d');
  if (!ctx) throw new Error('Camera frame unavailable');
  ctx.drawImage(videoElement, 0, 0);
  const detections = await detect(frame);
  return detections.map((det, idx) => {
    const box = det.detection.box;
    const ratio = box.height / height;
    const distance = estimateClassroomDistance(ratio, depthFactor);
    const descriptor = Array.from(det.descriptor);
    const match = matchFaceToClassRoster(descriptor, enrolledStudents, confidenceThreshold);
    return {
      id: match ? `student-${match.student.id}` : `unknown-${idx}`,
      student_id: match?.student.id,
      student_name: match?.student.name ?? 'Unrecognized Face',
      roll_number: match?.student.roll_number,
      bounding_box: { x: box.x * 100 / width, y: box.y * 100 / height,
        width: box.width * 100 / width, height: ratio * 100 },
      confidence: match?.confidence ?? 0,
      distance_meters: distance,
      recommended_zoom: calculateRecommendedZoom(ratio, maxAllowedZoom),
      status: match ? 'VERIFIED' : 'UNENROLLED',
      landmarks: det.landmarks.positions.map(pt => ({ x: pt.x * 100 / width, y: pt.y * 100 / height })),
      raw_descriptor: validVector(descriptor) ? descriptor : undefined,
      row_tier: getRowTier(distance),
    };
  });
}

/**
 * Generates an authentic simulated multi-row classroom crowd of students
 * at diverse distances (front, middle, and back rows) for testing and evaluation.
 */
export function generateSimulatedClassroomFaces(
  enrolledStudents: Student[],
  depthFactor = 1.0,
  maxAllowedZoom = 4.0
): DetectedFace[] {
  if (enrolledStudents.length === 0) return [];

  // Seating configuration for demo classroom scene:
  // Row 1 (Front): 1.6m - 2.2m (Wide, large face box ~20-25% height)
  // Row 2 (Middle): 3.8m - 4.6m (Moderate, ~10-12% height)
  // Row 3 (Back): 6.8m - 7.6m (Far, ~4-6% height)
  const seatingLayout = [
    { row: 'FRONT', distance: 1.8 * depthFactor, box: { x: 20, y: 38, width: 22, height: 24 } },
    { row: 'FRONT', distance: 2.2 * depthFactor, box: { x: 62, y: 36, width: 20, height: 22 } },
    { row: 'MID', distance: 4.2 * depthFactor, box: { x: 14, y: 22, width: 12, height: 13 } },
    { row: 'MID', distance: 4.6 * depthFactor, box: { x: 44, y: 20, width: 11, height: 12 } },
    { row: 'MID', distance: 4.4 * depthFactor, box: { x: 74, y: 23, width: 12, height: 13 } },
    { row: 'BACK', distance: 7.2 * depthFactor, box: { x: 28, y: 12, width: 6.5, height: 7.0 } },
    { row: 'BACK', distance: 7.6 * depthFactor, box: { x: 58, y: 11, width: 6.0, height: 6.5 } },
  ];

  return seatingLayout.map((seat, idx) => {
    const student = enrolledStudents[idx % enrolledStudents.length];
    const heightRatio = seat.box.height / 100;
    const recommendedZoom = calculateRecommendedZoom(heightRatio, maxAllowedZoom);
    const baseVec = student.face_profile?.descriptor || generateDeterministicBiometricDescriptor(student.id);
    const noisyVec = generateNoisyDescriptor(baseVec, 0.05);

    return {
      id: `sim-seat-${idx}`,
      student_id: student.id,
      student_name: student.name,
      roll_number: student.roll_number,
      bounding_box: seat.box,
      confidence: 0.92 + (idx % 3) * 0.02,
      distance_meters: Math.round(seat.distance * 10) / 10,
      recommended_zoom: recommendedZoom,
      status: 'VERIFIED',
      raw_descriptor: noisyVec,
      row_tier: seat.row as 'FRONT' | 'MID' | 'BACK',
    };
  });
}
