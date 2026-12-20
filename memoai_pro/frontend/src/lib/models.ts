import type { RoleCode } from './roles';

export type Level = 'LICENCE' | 'MASTER' | 'DOCTORAT';
export type ProjectStatus = 'DRAFT' | 'IN_PROGRESS' | 'REVIEW' | 'VALIDATED' | 'ARCHIVED' | 'COMPLETED';

export interface User {
  id: number;
  email: string;
  first_name: string;
  last_name: string;
  full_name: string;
  phone?: string;
  photo?: string | null;
  role: RoleCode;
  language?: string;
  university?: string;
  faculty?: string;
  department?: string;
  student_number?: string;
  level?: '' | Level;
  academic_title?: string;
  speciality?: string;
  email_verified?: boolean;
  two_factor_enabled?: boolean;
  created_at?: string;
}

export interface AuthResponse {
  access: string;
  refresh: string;
  user: User;
}

export interface RegisterPayload {
  email: string;
  first_name: string;
  last_name: string;
  phone: string;
  password: string;
  password2: string;
  role: RoleCode;
  language: string;
  university: string;
  faculty: string;
  department: string;
  student_number: string;
  level: '' | Level;
  academic_title: string;
  speciality: string;
  admin_code: string;
}

export interface Chapter {
  id: number;
  project: number;
  parent: number | null;
  order: number;
  title: string;
  content: string | null;
  type: string;
  status: 'draft' | 'review' | 'validated';
  version: number;
  created_at?: string;
  updated_at?: string;
  children?: Chapter[];
}

export interface Project {
  id: number;
  user: number;
  folder?: number | null;
  title: string;
  theme?: string | null;
  level: Level;
  university?: string | null;
  faculty?: string | null;
  department?: string | null;
  field_of_study?: string | null;
  option?: string | null;
  laboratory?: string | null;
  country?: string | null;
  city?: string | null;
  academic_year?: string | null;
  language?: string;
  desired_pages?: number;
  status: ProjectStatus;
  status_label?: string;
  is_favorite?: boolean;
  tags?: string | null;
  created_at: string;
  updated_at: string;
  archived_at?: string | null;
  submitted_at?: string | null;
  validated_at?: string | null;
  /** Brouillon que l'administration va effacer à cette date (corbeille). */
  deletion_due_at?: string | null;
  review_comment?: string;
  export_allowed?: boolean;
  chapters: Chapter[];
  supervisor: number | null;
  co_supervisor: number | null;
  jury: number[];
  owner?: User;
  supervisor_detail?: User | null;
  co_supervisor_detail?: User | null;
  jury_detail?: User[];
  my_role?: 'OWNER' | 'SUPERVISOR' | 'CO_SUPERVISOR' | 'JURY' | 'ADMIN' | null;
  template?: number | null;
  template_detail?: { slug: string; name: string; cover_style: string; paid?: boolean } | null;
}

export type ProjectInput = Partial<Omit<Project, 'id' | 'chapters' | 'owner'>>;

export interface Reference {
  id: number;
  project: number;
  title: string;
  authors: string;
  year: number;
  journal?: string | null;
  doi?: string | null;
  isbn?: string | null;
  bibtex?: string | null;
  style?: string;
  created_at?: string;
}

export interface Collaborator {
  id: number;
  project: number;
  user: number;
  user_email: string;
  user_name: string;
  role: 'viewer' | 'editor' | 'owner';
  status: 'pending' | 'active' | 'revoked';
  can_edit: boolean;
  can_comment: boolean;
  can_export: boolean;
  can_share: boolean;
  invited_at: string;
}

export interface ShareLink {
  token: string;
  project: number;
  can_edit: boolean;
  can_comment: boolean;
  can_export: boolean;
  expires_at: string | null;
  created_at: string;
  url: string;
}

export interface Comment {
  id: number;
  user: Pick<User, 'id' | 'email' | 'full_name' | 'role'>;
  project: number | null;
  chapter: number | null;
  parent: number | null;
  content: string;
  resolved: boolean;
  replies: Comment[];
  created_at: string;
}

export interface AppNotification {
  id: number;
  actor_name: string | null;
  verb: string;
  target_type: string;
  target_id: number;
  description: string;
  read: boolean;
  created_at: string;
}

export interface AiTask {
  ai_task_id: number;
  status: 'PENDING' | 'PROCESSING' | 'COMPLETED' | 'FAILED';
  error: string | null;
}

export interface AdminUser extends User {
  is_active: boolean;
  projects_count: number;
}

export interface AdminStats {
  users_total: number;
  users_active: number;
  users_by_role: Record<string, number>;
  projects_total: number;
  projects_by_status: Record<string, number>;
  payments_total: number;
  payments_succeeded: number;
  revenue: number;
  conversion_rate: number;
  ai_tasks_total: number;
  templates_sold: number;
  templates_revenue: number;
}

export interface TemplateOutlineItem { title: string; type: string; sections: string[]; }
export interface TemplateStructureItem {
  title: string; type: string; guidance: string; sections: { title: string; guidance: string }[];
}

export interface MemoirTemplate {
  slug: string;
  name: string;
  tagline: string;
  description: string;
  level: '' | Level;
  level_label: string;
  domain: string;
  cover_style: string;
  cover_label: string;
  accent_color: string;
  price: string;
  /** Prix payé aujourd'hui (prix promotionnel pendant une promotion). */
  current_price?: string;
  on_promo?: boolean;
  promo_until?: string | null;
  currency: string;
  /** Modèle à 0 FCFA, disponible pour tous sans paiement. */
  is_free?: boolean;
  owned: boolean;
  outline: TemplateOutlineItem[];
  structure: TemplateStructureItem[] | null;
}

export type OperatorCode = 'orange' | 'moov' | 'wave';

export interface TemplatePurchase {
  id: number;
  template_slug: string;
  template_name: string;
  status: 'PENDING' | 'SUBMITTED' | 'PAID' | 'FAILED' | 'CANCELLED';
  provider: string;
  operator: OperatorCode | '';
  payer_phone: string;
  failure_reason: string;
  amount: string;
  currency: string;
  amount_charged: string | null;
  checkout_url: string;
  transaction_reference: string;
  created_at: string;
  paid_at: string | null;
}

/** Paiement B-Pay : opérateurs proposés. */
export interface PaymentOptions {
  enabled: boolean;
  operators: { code: OperatorCode; label: string; hint: string }[];
}

/** Bibliothèque : document vendu aux étudiants (téléchargé par morceaux). */
export interface LibraryItem {
  id: number;
  title: string;
  description: string;
  price: string;
  currency: string;
  file_name: string;
  content_type: string;
  size: number;
  chunk_count: number;
  owned: boolean;
  /** Adresse signée de l'image de couverture ; null : couverture dessinée par le site. */
  cover_url: string | null;
  created_at: string;
}

export interface AdminLibraryItem extends Omit<LibraryItem, 'owned'> {
  is_ready: boolean;
  is_published: boolean;
  sales: number;
  revenue: string;
  chunk_size?: number;
}

export interface LibraryPurchase {
  id: number;
  item_id: number;
  item_title: string;
  status: 'PENDING' | 'PAID' | 'FAILED' | 'CANCELLED';
  amount: string;
  currency: string;
  amount_charged: string | null;
  checkout_url: string;
  provider: string;
  operator: OperatorCode | '';
  payer_phone: string;
  failure_reason: string;
  created_at: string;
  paid_at: string | null;
}

/** Administration : mémoire d'un utilisateur. */
export interface AdminProject {
  id: number;
  title: string;
  theme: string | null;
  level: string;
  university: string | null;
  status: string;
  status_label: string;
  author_name: string;
  author_email: string;
  chapters_count: number;
  created_at: string;
  updated_at: string;
  submitted_at: string | null;
  validated_at: string | null;
  deletion_due_at: string | null;
}

export type AnnouncementAction = 'validation' | 'effacement' | 'annuler_effacement';

/** Administration : prix d'un modèle de mémoire et promotion. */

/** Formule d'abonnement (prix et promotion fixés par l'administrateur). */
export interface SubscriptionPlan {
  slug: string;
  name: string;
  tagline: string;
  duration_days: number;
  price: string;
  promo_price: string | null;
  promo_until: string | null;
  current_price: string;
  on_promo: boolean;
  monthly_price: string;
  currency: string;
  features: string[];
  is_featured: boolean;
  is_active: boolean;
}

/** Administration : formule avec le nombre d'abonnés en cours. */
export interface AdminSubscriptionPlan extends SubscriptionPlan {
  subscribers: number;
}

/** Paiement d'une formule ; une fois payé, l'abonnement court de starts_at à expires_at. */
export interface Subscription {
  id: number;
  plan_slug: string;
  plan_name: string;
  duration_days: number;
  status: 'PENDING' | 'PAID' | 'FAILED' | 'CANCELLED';
  amount: string;
  currency: string;
  amount_charged: string | null;
  checkout_url: string;
  transaction_reference: string;
  provider: string;
  operator: OperatorCode | '';
  payer_phone: string;
  failure_reason: string;
  starts_at: string | null;
  expires_at: string | null;
  created_at: string;
  paid_at: string | null;
}

export interface MySubscription {
  /** Faux pour l'encadrement et l'administration : seuls les étudiants s'abonnent. */
  required: boolean;
  active: boolean;
  subscription: Subscription | null;
}
