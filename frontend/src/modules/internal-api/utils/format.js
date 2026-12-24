export const formatDate = (value) => value ? new Date(value).toLocaleString() : 'Not reported';
export const formatNumber = (value) => value === null || value === undefined ? 'Not reported' : Number(value).toLocaleString();
export const dateInputValue = (value) => value ? new Date(value).toISOString().slice(0, 16) : '';
