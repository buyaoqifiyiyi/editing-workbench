export type NodeKind = 'asset' | 'prompt' | 'image' | 'video';
export type NodeStatus = 'ready' | 'generating' | 'error';

export interface ProjectSummary {
  id: string;
  title: string;
  dir: string;
  managed?: boolean;
  node_count: number;
  asset_count: number;
  image_count: number;
  video_count: number;
  approved_count: number;
  total_duration: number;
  preview_path?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface CanvasTake {
  local_path?: string | null;
  remote_url?: string | null;
  source?: string;
  model?: string;
  prompt?: string;
  duration?: number | null;
  fps?: number | null;
  resolution?: string | null;
  aspect_ratio?: string | null;
  cfr?: boolean | null;
  cost?: string | null;
  created_at?: string;
  exists?: boolean;
}

export interface CanvasShot {
  order: number;
  duration_sec?: number;
  source_in?: number;
  scene?: string;
  episode?: string;
  entry_bridge?: string;
  audio_bridge?: string;
  beat_change?: string;
  script?: string;
  subtitle?: string;
  voice_node?: string;
  music_node?: string;
  sfx_node?: string;
  original_volume?: number;
  prompt?: string;
}

export interface CanvasComment {
  review_id?: string;
  timeline_sec?: number;
  text: string;
  time_sec: number;
  take: number;
}

export interface CanvasNode {
  id: string;
  kind: NodeKind;
  title: string;
  source?: string;
  prompt?: string;
  model?: string;
  status: NodeStatus;
  approved: boolean;
  approved_take?: number | null;
  locked?: boolean;
  shot?: CanvasShot | null;
  comments?: CanvasComment[];
  position: { x: number; y: number };
  takes: CanvasTake[];
  active_take: number;
  error?: string;
  updated_at?: string;
}

export interface CanvasEdge {
  id: string;
  source: string;
  target: string;
  label?: string;
}

export interface CanvasDoc {
  review?: { id: string; local_path: string; draft: boolean; episode?: string } | null;
  version: number;
  revision: number;
  project_id: string;
  title: string;
  updated_at: string;
  nodes: CanvasNode[];
  edges: CanvasEdge[];
  format?: { fps?: number; width?: number; height?: number };
  budget?: Record<string, number>;
  series?: string;
  jobs?: Array<{
    id: string;
    node_id?: string;
    provider_id?: string;
    model_id?: string;
    offering_key?: string;
    kind?: string;
    status: string;
    error?: string;
    cost?: { label?: string; amount?: number; currency?: string };
  }>;
}

export interface ProviderItem {
  id: string;
  name: string;
  kind: 'wuwu' | 'orbis' | 'up8' | 'custom' | string;
  base_url: string;
  catalog_url?: string;
  protocol?: string;
  download_auth?: string;
  enabled?: boolean;
  has_api_key?: boolean;
  api_key_masked?: string;
  model_count?: number;
  models?: Array<{
    id: string; display_name?: string; modality?: string;
    local_rate?: { base: number; currency: string; mode: string };
    offerings?: Array<{ route_name?: string; pricing?: { summary?: string; local?: boolean; base?: number; currency?: string; mode?: string } }>;
  }>;
}

export interface ProviderTemplate {
  id: string;
  name: string;
  kind: string;
  base_url: string;
  catalog_url?: string;
  protocol?: string;
  download_auth?: string;
  notes?: string;
}

export interface ProvidersResponse {
  providers: ProviderItem[];
  templates?: ProviderTemplate[];
  uploader?: { mode?: string; url?: string };
}
