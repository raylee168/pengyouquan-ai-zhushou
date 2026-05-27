export type PlanId = 'watermark' | 'hd' | 'creative_3';

export type TaskStatus = 'pending' | 'processing' | 'success' | 'failed' | 'refunded';

export interface UserProfile {
  id: string;
  nickname: string;
  token_balance: number;
  gift_token_balance: number;
  paid_token_balance: number;
}

export interface Plan {
  id: PlanId;
  name: string;
  tokens: number;
  description: string;
  recommended?: boolean;
}

export interface UploadedPhoto {
  photo_id: string;
  thumbnail_url: string;
  original_url: string;
  width: number;
  height: number;
}

export interface AnalysisResult {
  scene: string;
  mood: string;
  copy_style: string;
  location: string;
  main_photo_id: string;
  title: string;
  copy_text: string;
  template_id: string;
  labels: {
    scenes: Record<string, string>;
    moods: Record<string, string>;
    copy_styles: Record<string, string>;
  };
  photos: UploadedPhoto[];
}

export interface Album {
  album_id: string;
  task_id: string;
  title: string;
  copy_text: string;
  image_url: string;
  thumbnail_url: string;
  plan: PlanId;
  tokens_consumed: number;
  has_watermark: boolean;
  can_redownload: boolean;
  created_at: string;
}

export interface Task {
  id: string;
  status: TaskStatus;
  progress: number;
  plan?: PlanId;
  tokens_charged: number;
  error_message?: string;
}

export interface TokenTransaction {
  id: string;
  type: 'gift' | 'recharge' | 'consume' | 'refund';
  amount: number;
  balance_after: number;
  description: string;
  created_at: string;
}
