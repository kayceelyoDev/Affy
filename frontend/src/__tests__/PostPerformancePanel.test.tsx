import { describe, it, expect } from 'vitest';
import {
  PostPerformancePanel,
  buildPostsCsv,
  PostPerformanceItem,
} from '../components/analytics/PostPerformancePanel';

describe('PostPerformancePanel & CSV Export', () => {
  it('exports PostPerformancePanel component', () => {
    expect(PostPerformancePanel).toBeDefined();
  });

  it('builds valid RFC-style CSV rows with escaped captions and metrics', () => {
    const samplePosts: PostPerformanceItem[] = [
      {
        id: 1,
        rank: 1,
        product_id: 10,
        product_name: 'ROBOT 10000MAH POWERBANK',
        render_id: 1,
        buffer_post_id: 'buf_1',
        tiktok_item_id: '7710825333523615028',
        external_link: 'https://www.tiktok.com/@demo_creator/video/7710825333523615028',
        caption: 'Line 1 "quoted"\nLine 2 #fyp',
        hook_style: 'Problem-Solution',
        style_id: 'punchy_zoom',
        status: 'published',
        posted_date: '2026-11-22',
        playable_url: 'https://res.cloudinary.com/demo/video/upload/test.mp4',
        fallback_video_url: '/api/renders/1/video',
        poster_url: 'https://res.cloudinary.com/demo/video/upload/so_1/test.jpg',
        views: 332,
        views_period_gain: 332,
        reactions: 7,
        comments: 1,
        shares: 2,
        reach: 12,
        eng_rate: 3.01,
        watch_time_min: 4.95,
        avg_watch_time_sec: 3.72,
        orders_count: 2,
        gmv: 798.5,
        commission: 79.85,
        daily_history: [{ date: '2026-11-22', views: 332, reactions: 7, comments: 1, shares: 2 }],
      },
    ];

    const csv = buildPostsCsv(samplePosts);
    const lines = csv.split('\n');
    expect(lines.length).toBe(2);
    expect(lines[0]).toContain('"Video Views"');
    expect(lines[0]).toContain('"Eng. Rate (%)"');
    expect(lines[1]).toContain('"ROBOT 10000MAH POWERBANK"');
    expect(lines[1]).toContain('"Line 1 ""quoted"" Line 2 #fyp"');
    expect(lines[1]).toContain('"332"');
    expect(lines[1]).toContain('"3.01"');
    expect(lines[1]).toContain('"798.50"');
  });
});
