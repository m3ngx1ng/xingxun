<template>
  <a-modal
    :open="open"
    :title="`\u6307\u7eb9\u5173\u8054\u7ad9\u70b9\uff1a${fingerName}`"
    :footer="null"
    width="800px"
    @cancel="close"
  >
    <a-table
      :dataSource="dataSource"
      :columns="columns"
      :loading="loading"
      :pagination="false"
      size="small"
      :rowKey="record => record._id || record.site || record.url"
      :scroll="{ y: 400 }"
    >
      <template #bodyCell="{ column, record, index }">
        <template v-if="column.key === 'index'">
          {{ (pagination.current - 1) * pagination.pageSize + index + 1 }}
        </template>
        <template v-else-if="column.key === 'site'">
          <a :href="record.site || record.url" target="_blank" style="color: #00bcd4;">
            {{ record.site || record.url }}
          </a>
        </template>
      </template>
    </a-table>

    <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 16px;">
      <span style="color: rgba(0,0,0,.65);">
        &#x5171; {{ pagination.total }} &#x4E2A;&#x5173;&#x8054;&#x7AD9;&#x70B9;
      </span>
      <a-pagination
        v-model:current="pagination.current"
        v-model:pageSize="pagination.pageSize"
        :total="pagination.total"
        :pageSizeOptions="['10', '20', '50', '100']"
        show-size-changer
        size="small"
        @change="fetchSites"
        @showSizeChange="fetchSites"
      />
    </div>
  </a-modal>
</template>

<script setup>
import { reactive, ref, watch } from 'vue';
import { message } from 'ant-design-vue';
import request from '../utils/request';

const props = defineProps({
  open: { type: Boolean, default: false },
  fingerName: { type: String, default: '' },
  taskId: { type: String, default: '' }
});
const emit = defineEmits(['update:open']);

const loading = ref(false);
const dataSource = ref([]);
const pagination = reactive({ current: 1, pageSize: 20, total: 0 });
const columns = [
  { title: '\u5e8f\u53f7', key: 'index', width: 60, align: 'center' },
  { title: '\u7ad9\u70b9 URL', key: 'site', width: 300 },
  { title: '\u6807\u9898', key: 'title', dataIndex: 'title', width: 200 },
  { title: '\u72b6\u6001\u7801', key: 'status', dataIndex: 'status', width: 100 }
];

const close = () => emit('update:open', false);

const fetchSites = async () => {
  if (!props.open || !props.fingerName) return;
  loading.value = true;
  try {
    const params = {
      finger: props.fingerName,
      page: pagination.current,
      size: pagination.pageSize
    };
    if (props.taskId) params.task_id = props.taskId;
    const res = await request.get('/site/', { params });
    dataSource.value = res.items || res.data?.items || [];
    pagination.total = Number(res.total ?? res.data?.total) || 0;
  } catch (error) {
    dataSource.value = [];
    pagination.total = 0;
    message.error('\u83b7\u53d6\u5173\u8054\u7ad9\u70b9\u5931\u8d25');
  } finally {
    loading.value = false;
  }
};

watch(
  () => [props.open, props.fingerName, props.taskId],
  ([open]) => {
    if (!open) return;
    pagination.current = 1;
    fetchSites();
  }
);
</script>
